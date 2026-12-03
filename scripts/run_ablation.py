"""Chạy bốn ô ablation còn thiếu của bảng 2×2 cho A2 bản đối chiếu, XEN KẼ từng câu.

Bảng 2×2 (phiếu, mục 2) có tám lần chạy phân biệt được. Lượt 2 đã có A0 (tắt cả hai vị từ) và A2
ba mức (bật cả hai). Script này chạy bốn ô còn lại trên cùng đồ thị Postgres nhúng của `run_a2.py`:

- `A2-perm-only` ở ba mức: chỉ vị từ quyền;
- `A2-asof-only`, một lần: chỉ vị từ as-of. Ô này không phụ thuộc độ chặt, nên chấm cùng một
  file đầu ra ở cả ba mức, và bảng phải ghi rõ là ô dùng chung.

Mô hình, prompt, ngân sách truy hồi và cách xen kẽ xoay vòng giống `run_interleaved.py`.

`--reuse-from DIR` (thư mục của lượt 2) bật chế độ dùng lại. Prompt của `GenerativeKGQA` chỉ phụ
thuộc câu hỏi và danh sách sự kiện đã lấy. Vậy ở câu nào ô mới lấy về đúng danh sách sự kiện (đúng
thứ tự, đúng từng dòng in ra) như ô nguồn, prompt trùng từng byte, và sinh greedy cho cùng đầu ra.
Ô nguồn của `A2-perm-only` mức L là `A2` mức L; ô nguồn của `A2-asof-only` là `A0`. Câu dùng lại
được chép nguyên dòng từ ô nguồn, kể cả độ trễ đo lúc đó, và vết truy hồi ghi `reused_from`. Trước
khi dùng lại, vết truy hồi đã lưu của ô nguồn phải tái lập được từng câu, không thì dừng.
`--verify-reuse N` sinh lại N cặp (ô, câu) đã dùng lại, chọn ngẫu nhiên theo hạt giống cố định, và
so với dòng đã chép: đó là bằng chứng rằng sinh greedy trên máy này là tất định.

    uv run python scripts/run_ablation.py --out-dir results/round2 --reuse-from results/round2 --plan
    uv run --extra gen python scripts/run_ablation.py --out-dir results/round2 \
        --reuse-from results/round2 --verify-reuse 60

Chạy lại đúng lệnh thì tiếp tục từ chỗ còn thiếu.
"""

import argparse
import json
import platform
import random
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from a2_common import LEVELS, load_frozen_roles  # noqa: E402
from run_interleaved import _complete_rows  # noqa: E402

from a0.generative_qa import (  # noqa: E402
    DEFAULT_MODEL,
    DEFAULT_MODEL_REVISION,
    DEFAULT_RETRIEVAL_BUDGET,
    GenerativeKGQA,
)
from agent_graph.a2 import (  # noqa: E402
    GraphRetriever,
    Scope,
    connect_sync,
    create_tenant,
    load_events,
    principal_for_role,
    question_as_of,
)
from agent_graph.run import embedded_postgres  # noqa: E402
from evaluation.kg_index import KGEventIndex  # noqa: E402


@dataclass(frozen=True)
class Cell:
    name: str  # khoá nội bộ, cũng là hậu tố tên file
    branch: str  # tên nhánh khi chấm
    level: str | None  # None: ô không phụ thuộc độ chặt
    permission: bool
    asof: bool

    @property
    def source(self) -> str:
        """Ô của lượt 2 có prompt trùng ở mọi câu mà vị từ bị tắt không đổi được kết quả truy hồi."""
        return f"A2_{self.level}" if self.permission else "A0"


CELLS = (*(Cell(f"A2-perm-only_{level}", "A2-perm-only", level, True, False) for level in LEVELS),
         Cell("A2-asof-only", "A2-asof-only", None, False, True))


def _facts_text(events) -> list[str]:
    # Đúng hàm in sự kiện vào prompt: hai danh sách in ra giống nhau thì prompt giống nhau.
    return [GenerativeKGQA._format_fact(event) for event in events]


def _read_rows(path: Path) -> dict[int, dict]:
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        rows[int(row["question_id"])] = row
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--reuse-from", type=Path,
                        help="thư mục lượt 2 (a0/, a2/): chép đầu ra ở câu có prompt trùng từng byte")
    parser.add_argument("--verify-reuse", type=int, default=0,
                        help="sinh lại N cặp (ô, câu) đã chép để kiểm tính tất định")
    parser.add_argument("--plan", action="store_true", help="chỉ đếm số lượt phải sinh, không nạp mô hình")
    parser.add_argument("--eval-set", type=Path, default=ROOT / "eval_set" / "eval_set.json")
    parser.add_argument("--kg-dir", type=Path, default=ROOT / "data" / "wikidata_big" / "kg")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--revision", default=DEFAULT_MODEL_REVISION)
    parser.add_argument("--retrieval-budget", type=int, default=DEFAULT_RETRIEVAL_BUDGET)
    parser.add_argument("--max-new-tokens", type=int, default=128)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--limit", type=int, default=0, help="chỉ N câu đầu (chạy thử)")
    args = parser.parse_args()
    if args.verify_reuse and not args.reuse_from:
        parser.error("--verify-reuse cần --reuse-from")

    payload = json.loads(args.eval_set.read_text(encoding="utf-8"))
    questions = payload["questions"]
    expected = int(payload.get("n", 1500))
    if len(questions) != expected or len({int(q["uniq_id"]) for q in questions}) != expected:
        raise SystemExit(f"Locked eval set expected {expected} unique questions; found {len(questions)}")
    if args.limit:
        questions = questions[: args.limit]

    frozen = {level: load_frozen_roles(level) for level in LEVELS}
    grants = {principal_for_role(role_id): ids
              for _, allowed in frozen.values() for role_id, ids in allowed.items()}
    index = KGEventIndex.from_file(args.kg_dir / "full.txt")

    sources: dict[str, dict[int, dict]] = {}
    source_ids: dict[str, dict[int, list[int]]] = {}
    if args.reuse_from:
        sources["A0"] = _read_rows(args.reuse_from / "a0" / "outputs_A0.jsonl")
        for level in LEVELS:
            sources[f"A2_{level}"] = _read_rows(args.reuse_from / "a2" / f"outputs_A2_{level}.jsonl")
            source_ids[f"A2_{level}"] = {
                qid: [int(e) for e in row["retrieved_event_ids"]]
                for qid, row in _read_rows(args.reuse_from / "a2" / f"context_A2_{level}.jsonl").items()
            }

    out_dir = args.out_dir / "a2"
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {cell.name: out_dir / f"outputs_{cell.name}.jsonl" for cell in CELLS}
    context_paths = {cell.name: out_dir / f"context_{cell.name}.jsonl" for cell in CELLS}
    verify_path = out_dir / "verify_reuse.jsonl"
    done: dict[str, set[int]] = {}
    if not args.plan:
        for cell in CELLS:
            rows = _complete_rows(paths[cell.name])
            paths[cell.name].write_text("".join(rows), encoding="utf-8")
            done[cell.name] = {int(json.loads(row)["question_id"]) for row in rows}
            kept = [row for row in _complete_rows(context_paths[cell.name])
                    if int(json.loads(row)["question_id"]) in done[cell.name]]
            context_paths[cell.name].write_text("".join(kept), encoding="utf-8")
        verify_rows = _complete_rows(verify_path)
        verify_path.write_text("".join(verify_rows), encoding="utf-8")
        verified = {(json.loads(r)["cell"], int(json.loads(r)["question_id"])) for r in verify_rows}
    else:
        done = {cell.name: set() for cell in CELLS}
        verified = set()

    with embedded_postgres() as dsn:
        conn = connect_sync(dsn)
        try:
            started = time.perf_counter()
            tenant_id = create_tenant(conn, "a2-ablation")
            report = load_events(conn, tenant_id=tenant_id, kg_dir=args.kg_dir, grants=grants)
            print("load:", json.dumps(asdict(report)),
                  f"({time.perf_counter() - started:.1f}s)", flush=True)
            retriever = GraphRetriever(conn, tenant_id)

            # Bước 1 — truy hồi cho mọi (ô, câu) và quyết câu nào chép được. Chỉ SQL, không mô hình.
            plan: dict[tuple[str, int], dict] = {}
            for question in questions:
                qid = int(question["uniq_id"])
                as_of = question_as_of(question)
                source_facts = {}
                if args.reuse_from:
                    source_facts["A0"] = _facts_text(index.retrieve_question(question, args.retrieval_budget))
                for cell in CELLS:
                    role_id = frozen[cell.level][0][qid] if cell.level else None
                    scope = Scope(principal_for_role(role_id) if cell.permission else None,
                                  as_of if cell.asof else None)
                    events = retriever.retrieve(question, scope, args.retrieval_budget)
                    entry = {"scope": scope, "role_id": role_id, "ids": [e[0] for e in events],
                             "reused_from": None}
                    if args.reuse_from:
                        if cell.source not in source_facts:
                            # Ô nguồn là A2 mức L: tái lập vết đã lưu trước khi tin nó.
                            full = Scope(principal_for_role(role_id), as_of)
                            source_events = retriever.retrieve(question, full, args.retrieval_budget)
                            if [e[0] for e in source_events] != source_ids[cell.source][qid]:
                                raise SystemExit(f"câu {qid}: truy hồi {cell.source} không khớp vết "
                                                 "đã lưu ở lượt 2; không chép được")
                            source_facts[cell.source] = _facts_text(source_events)
                        if _facts_text(events) == source_facts[cell.source]:
                            entry["reused_from"] = cell.source
                    plan[(cell.name, qid)] = entry

            to_generate = {cell.name: sum(1 for q in questions
                                          if plan[(cell.name, int(q["uniq_id"]))]["reused_from"] is None)
                           for cell in CELLS}
            reusable = [(cell.name, int(q["uniq_id"])) for cell in CELLS for q in questions
                        if plan[(cell.name, int(q["uniq_id"]))]["reused_from"] is not None]
            rng = random.Random(args.seed)  # noqa: S311 — chọn mẫu tái lập được, không dùng cho bảo mật
            to_verify = set(rng.sample(sorted(reusable), min(args.verify_reuse, len(reusable))))
            for cell in CELLS:
                print(f"{cell.name:>22}: sinh mới {to_generate[cell.name]:>4}, "
                      f"chép từ {cell.source if args.reuse_from else '-'} "
                      f"{len(questions) - to_generate[cell.name]:>4}", flush=True)
            print(f"Tổng: {sum(to_generate.values())} lượt sinh mới + {len(to_verify)} lượt kiểm chép.",
                  flush=True)
            if args.plan:
                return 0

            remaining = sum(1 for (name, qid), entry in plan.items()
                            if qid not in done[name] and entry["reused_from"] is None)
            remaining += len(to_verify - verified)
            engine = (GenerativeKGQA(index, args.model, args.max_new_tokens, args.threads, args.revision)
                      if remaining else None)

            streams = {name: path.open("a", encoding="utf-8", newline="\n") for name, path in paths.items()}
            context_streams = {name: path.open("a", encoding="utf-8", newline="\n")
                               for name, path in context_paths.items()}
            verify_stream = verify_path.open("a", encoding="utf-8", newline="\n")
            try:
                run_started, generated = time.perf_counter(), 0
                for i, question in enumerate(questions):
                    qid = int(question["uniq_id"])
                    shift = i % len(CELLS)
                    for cell in CELLS[shift:] + CELLS[:shift]:
                        entry = plan[(cell.name, qid)]
                        source = entry["reused_from"]
                        needs_verify = (cell.name, qid) in to_verify and (cell.name, qid) not in verified
                        if qid in done[cell.name] and not needs_verify:
                            continue
                        prediction = None
                        if source is None or needs_verify:
                            engine.event_index = retriever.scoped(entry["scope"])
                            started = time.perf_counter()
                            prediction = engine.predict(question, args.retrieval_budget)
                            latency_ms = (time.perf_counter() - started) * 1000
                            if prediction["retrieved_event_ids"] != entry["ids"]:
                                raise SystemExit(f"câu {qid}, {cell.name}: truy hồi đổi giữa hai lần gọi")
                            generated += 1
                        if needs_verify:
                            reused = sources[source][qid]
                            fresh = {"answer": prediction["answer"], "reasoning": prediction["reasoning"],
                                     "tokens": prediction["tokens"]}
                            verify_stream.write(json.dumps({
                                "cell": cell.name, "question_id": qid, "source": source,
                                "identical": all(reused[k] == v for k, v in fresh.items()),
                                "fresh": fresh, "fresh_latency_ms": round(latency_ms, 3),
                            }, ensure_ascii=False) + "\n")
                            verify_stream.flush()
                        if qid in done[cell.name]:
                            continue
                        if source is None:
                            row = {"question_id": qid, "answer": prediction["answer"],
                                   "reasoning": prediction["reasoning"],
                                   "latency_ms": round(latency_ms, 3), "tokens": prediction["tokens"]}
                        else:
                            reused = sources[source][qid]
                            row = {key: reused[key] for key in
                                   ("question_id", "answer", "reasoning", "latency_ms", "tokens")}
                        scope = entry["scope"]
                        context_streams[cell.name].write(json.dumps({
                            "question_id": qid, "role_id": entry["role_id"],
                            "as_of_year": None if scope.as_of is None else scope.as_of.year,
                            "retrieved_event_ids": entry["ids"], "reused_from": source,
                        }, ensure_ascii=False) + "\n")
                        context_streams[cell.name].flush()
                        streams[cell.name].write(json.dumps(row, ensure_ascii=False) + "\n")
                        streams[cell.name].flush()
                    elapsed = time.perf_counter() - run_started
                    eta = (remaining - generated) * elapsed / generated if generated else 0.0
                    print(f"\r{i + 1}/{len(questions)} câu, {generated}/{remaining} lượt sinh, "
                          f"{elapsed / 60:.1f} phút, còn ~{eta / 60:.0f} phút", end="", flush=True)
                print("", flush=True)
            finally:
                for stream in (*streams.values(), *context_streams.values(), verify_stream):
                    stream.close()
        finally:
            conn.close()

    verify_rows = [json.loads(line) for line in verify_path.read_text(encoding="utf-8").splitlines()]
    verify_summary = {"checked": len(verify_rows),
                      "identical": sum(row["identical"] for row in verify_rows),
                      "seed": args.seed, "file": verify_path.name}
    environment = {"python": platform.python_version(), "platform": platform.platform()}
    if engine is not None:
        import transformers  # đã được GenerativeKGQA nạp; ở đây chỉ để ghi phiên bản
        environment |= {"torch": engine.torch.__version__, "transformers": transformers.__version__}
    for cell in CELLS:
        metadata = {
            "branch": cell.branch,
            "tightness": cell.level,
            "shared_across_tightness": cell.level is None,
            "implementation": "A2 bản đối chiếu: agent_graph.a2, truy vấn đồ thị trên Postgres nhúng",
            "permission_filter": cell.permission,
            "asof_filter": cell.asof,
            "permission_granularity": "sự kiện: edge_acl, edges.id = event id (số dòng full.txt)",
            "model": args.model,
            "model_revision": engine.resolved_revision if engine else args.revision,
            "requested_revision": args.revision,
            "device": "cpu", "threads": args.threads,
            "retrieval_budget_events": args.retrieval_budget, "max_new_tokens": args.max_new_tokens,
            "runner": "scripts/run_ablation.py: bốn ô ablation xen kẽ từng câu, xoay vòng thứ tự",
            "generated": to_generate[cell.name],
            "reused": len(questions) - to_generate[cell.name],
            "reused_from": f"{args.reuse_from.as_posix()}: {cell.source}" if args.reuse_from else None,
            "reuse_rule": ("chép dòng của ô nguồn khi danh sách sự kiện in vào prompt trùng từng dòng; "
                           "độ trễ của dòng chép là độ trễ đo ở ô nguồn") if args.reuse_from else None,
            "verify_reuse": verify_summary if args.reuse_from else None,
            "environment": environment,
            "load_report": asdict(report),
        }
        suffix = cell.name.removeprefix(cell.branch).lstrip("_")
        name = f"run_metadata_{cell.branch}{'_' + suffix if suffix else ''}.json"
        (out_dir / name).write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Kiểm chép:", json.dumps(verify_summary))
    print("Xong:", ", ".join(str(path) for path in paths.values()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
