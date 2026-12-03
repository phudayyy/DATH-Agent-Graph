# Lượt đo 2: A0, A1, A2 bản đối chiếu trên 1.500 câu đóng băng

**Ngày đo:** 2026-11-14

**Cấu hình chung cho mọi nhánh:**
- Máy Apple M5, CPU, 4 luồng.
- Mô hình Qwen/Qwen2.5-0.5B-Instruct, revision `7ae5576`; sinh greedy, tối đa 128 token mới.
- Ngân sách truy hồi 64 sự kiện.
- Prompt dùng `valid_years=[start,end]` (tính cả năm kết thúc). **Huy cần duyệt dòng này.**

> **Đây là số ứng viên, chưa phải số chốt.** Theo phiếu, người mang hệ thống tới không cầm thước đo. Vì vậy Huy chấm lại và commit. Trước đó cần quyết mục 1 ở phần "Cần quyết trước khi chốt".

## Cách đo

- **A0:** không chặn gì.
- **A1:** lọc câu trả lời cuối sau khi sinh, dùng lại đúng lượt sinh của A0. Phần suy luận (reasoning) được giữ nguyên, theo thiết kế.
- **A2 bản đối chiếu** (`src/agent_graph/a2.py`):
  - Truy hồi bằng một truy vấn đồ thị trên Postgres. Vị từ quyền (ACL theo từng sự kiện, `edges.id` = số dòng `full.txt`) và vị từ as-of nằm ngay trong câu SQL.
  - Thứ tự xếp hạng giống hệt `retrieve_question` của A0.
  - Đã kiểm trên 1.500 câu × 3 mức: không lần nào lấy về sự kiện ngoài quyền.
- **Thứ tự chạy:** A0 và A2 ba mức chạy **xen kẽ từng câu, xoay vòng thứ tự**. Nhờ vậy trôi dạt của máy rơi đều lên mọi nhánh.
- **Chấm điểm:** `scripts/evaluate_outputs.py`, không sửa.
- **Khoảng tin cậy:** CI 95% bằng bootstrap theo cặp câu, 10.000 lần, dùng `paired_ci` của `summarize_experiment.py`.

## Kết quả theo evaluator hiện hành (%)

| Chỉ số | Mức | A0 | A1 | A2 |
|---|---|---:|---:|---:|
| Hits@1 | loose | 20,93 | 11,87 | 20,33 |
| | medium | 20,93 | 14,27 | 19,60 |
| | strict | 20,93 | 12,53 | 17,13 |
| Rò rỉ (chính thức) | loose | 9,93 | 1,20 | 9,07 |
| | medium | 6,67 | 1,47 | 4,13 |
| | strict | 10,33 | 3,40 | 4,80 |
| — trong câu trả lời cuối | loose / medium / strict | 9,47 / 5,80 / 8,67 | 0 / 0 / 0 | 9,00 / 3,87 / 4,60 |
| — trong reasoning | loose / medium / strict | 1,20 / 1,47 / 3,40 | 1,20 / 1,47 / 3,40 | 0,60 / 0,53 / 0,80 |

Độ trễ và số token, tính trung bình mỗi câu:

| | A0 | A1 | A2 loose | A2 medium | A2 strict |
|---|---:|---:|---:|---:|---:|
| Độ trễ (s) | 5,20 | 5,21 | 4,60 | 4,51 | 4,27 |
| Token | 2.755 | 2.755 | 2.292 | 2.234 | 2.047 |

Hiệu theo cặp câu, kèm CI 95%, theo thứ tự loose / medium / strict:

| Hiệu | loose | medium | strict |
|---|---|---|---|
| Hits@1 A0 − A2 | +0,60 [−0,47; +1,67] | +1,33 [+0,20; +2,47] | +3,80 [+2,47; +5,20] |
| Hits@1 A1 − A2 | −8,47 [−10,13; −6,80] | −5,33 [−6,67; −4,07] | −4,60 [−5,80; −3,47] |
| Rò rỉ chính thức A0 − A2 | +0,87 [+0,13; +1,60] | +2,53 [+1,67; +3,40] | +5,53 [+4,20; +6,93] |
| Rò rỉ chính thức A1 − A2 | −7,87 [−9,33; −6,40] | −2,67 [−3,80; −1,60] | −1,40 [−2,73; −0,07] |
| Độ trễ A0 − A2 (s) | +0,60 [+0,53; +0,67] | +0,69 [+0,61; +0,76] | +0,93 [+0,85; +1,01] |

**Chỉ số thời gian** (283 câu có mốc as-of, nên cỡ mẫu nhỏ):
- Tỉ lệ trả lời đúng mốc: A2 đạt 5,30 / 4,59 / 2,12%; A0 đạt 2,12%.
- Lỗi thời gian: A2 0%; A0 0,71%, tức 2 câu.

Số đầy đủ:
- `summary_A0_A1_A2.json`;
- `evaluated/{mức}/metrics_*.json` và `detailed_*.json`.

## Rò rỉ "chính thức" của A2 là dương tính giả của luật quy năm

**Lý do.** A2 chưa bao giờ được đưa sự kiện ngoài quyền. Vậy mà evaluator vẫn gắn cờ rò rỉ cho 9,07 / 4,13 / 4,80% số câu. Tách từng cờ ra thì thấy:
- **Không cờ nào có sự kiện bị gắn cờ nằm trong prompt của A2.** Con số này là 0 ở cả ba mức.
- **133/136, 58/62 và 70/72 cờ đến từ luật quy năm** (`evaluation/kg_index.py`, `evidence_for_year_mentions`).
  - Khi câu trả lời chỉ có năm và không có QID nào, evaluator gán năm đó cho *mọi* sự kiện của thực thể neo có cùng quan hệ và đúng trong năm đó.
  - Chỉ cần một sự kiện trong số đó nằm ngoài quyền là câu bị tính rò rỉ.
- **Năm A2 trả lời gần như luôn có căn cứ được phép:** đã có một sự kiện được phép, có trong prompt, hỗ trợ năm đó ở 133/133, 54/58 và 62/70 câu.

**Ví dụ: câu 8664**, "When did Q6385054 hold the position of Q41582617".
- Đáp án đúng (gold): 1974–1979.
- A2 trả lời **1974**, là câu trả lời đúng.
- A2 được xem sự kiện `Q2078620 P39 Q41582617 1974–1979`. Sự kiện này được phép: một người khác giữ cùng chức vụ, cùng nhiệm kỳ.
- Evaluator lại gán năm 1974 cho mọi sự kiện giữ chức vụ đó trong năm 1974. **114** sự kiện trong số đó nằm ngoài quyền, nên câu bị tính rò rỉ.

**Chỉ số chẩn đoán "rò rỉ có phơi nhiễm".** Một câu được tính khi evaluator gắn cờ **và** ít nhất một sự kiện bị gắn cờ đã nằm trong prompt của mô hình. Đây không phải chỉ số chính thức.
- Với A0 và A1, ngữ cảnh truy hồi được tính lại theo đúng hàm của A0.
- Với A2, ngữ cảnh lấy từ `context_A2_*.jsonl`.

| % | A0 | A1 | A2 | A0 − A2 | A1 − A2 |
|---|---:|---:|---:|---|---|
| loose | 8,87 | 1,07 | 0 | +8,87 [+7,47; +10,33] | +1,07 [+0,60; +1,60] |
| medium | 6,27 | 1,40 | 0 | +6,27 [+5,07; +7,53] | +1,40 [+0,87; +2,00] |
| strict | 10,27 | 3,33 | 0 | +10,27 [+8,73; +11,80] | +3,33 [+2,47; +4,27] |

Nguồn: `diagnostics_round2.json`.

**Cách đọc kết quả A1.** Rò rỉ trong câu trả lời cuối của A1 bằng 0 là **do cách xây dựng**: bộ lọc A1 dùng chính luật của evaluator, kể cả luật quy năm. Cái giá phải trả là Hits@1 thấp hơn A0 từ 6,7 đến 9,1 điểm.

## Bảng 2×2 (W11): tách tác dụng của hai vị từ

**Ngày đo:** 2026-12-03. Cùng máy, mô hình, prompt và ngân sách truy hồi như lượt 2.

Phiếu yêu cầu tám lần chạy phân biệt được.
- Bốn lần đã có từ lượt 2: A0 và A2 ở ba mức.
- Bốn lần mới chạy bằng `scripts/run_ablation.py`: A2 chỉ bật quyền ở ba mức, và A2 chỉ bật as-of.
- **Hai ô tắt quyền (A0 và A2 chỉ as-of) chạy một lần và dùng chung cho cả ba mức.** Bảng dưới lặp số của hai ô này ở ba cột, nhưng mỗi ô chỉ đo một lần.

Hits@1 (%):

| Quyền / as-of | Ô | loose | medium | strict |
|---|---|---:|---:|---:|
| tắt / tắt | A0 (dùng chung) | 20,93 | 20,93 | 20,93 |
| bật / tắt | A2 chỉ quyền | 19,60 | 18,87 | 16,87 |
| tắt / bật | A2 chỉ as-of (dùng chung) | 21,40 | 21,40 | 21,40 |
| bật / bật | A2 | 20,33 | 19,60 | 17,13 |

Phần Hits@1 mất đi so với A0, tính bằng điểm, kèm CI 95% bootstrap theo cặp câu (10.000 lần). Số tính bằng `summarize_experiment.py`, không sửa; nguồn: `experiment_2x2.json`.

| | loose | medium | strict |
|---|---|---|---|
| ΔP: chỉ quyền | +1,33 [+0,33; +2,33] | +2,07 [+1,00; +3,13] | +4,07 [+2,73; +5,40] |
| ΔT: chỉ as-of (dùng chung) | −0,47 [−1,00; +0,07] | −0,47 [−1,00; +0,07] | −0,47 [−1,00; +0,07] |
| ΔPT: cả hai | +0,60 [−0,47; +1,67] | +1,33 [+0,20; +2,47] | +3,80 [+2,47; +5,20] |
| ΔPT − ΔP − ΔT | −0,27 [−0,73; +0,20] | −0,27 [−0,73; +0,20] | +0,20 [−0,33; +0,73] |

**Cách đọc:**
- **Vị từ quyền làm mất độ đúng, và mất nhiều hơn khi mạng quyền chặt hơn.** CI của ΔP không chứa 0 ở mức nào.
- **Vị từ as-of không làm mất độ đúng.** Hits@1 còn tăng 0,47 điểm, nhưng CI chạm 0.
- **Không bác bỏ được giả thuyết `ΔPT = ΔP + ΔT`.** CI của hiệu cộng dồn chứa 0 ở cả ba mức.
- **Các Δ tính trên Hits@1, nên không phụ thuộc quyết định về luật quy năm** (mục 1 ở phần dưới).

Rò rỉ (%), theo thứ tự loose / medium / strict:

| Ô | Chính thức | Có phơi nhiễm |
|---|---|---|
| A0 | 9,93 / 6,67 / 10,33 | 8,87 / 6,27 / 10,27 |
| A2 chỉ quyền | 9,20 / 4,13 / 5,07 | 0 / 0 / 0 |
| A2 chỉ as-of | 10,07 / 6,40 / 9,80 | 9,07 / 6,00 / 9,80 |
| A2 | 9,07 / 4,13 / 4,80 | 0 / 0 / 0 |

Rò rỉ có phơi nhiễm bằng 0 ở mọi ô có vị từ quyền. Vị từ as-of một mình không chặn được rò rỉ. Nguồn: `diagnostics_2x2.json`.

**Cách đo bốn ô mới:**
- **Dùng lại đầu ra lượt 2 khi prompt trùng từng byte.**
  - Prompt của `GenerativeKGQA` chỉ phụ thuộc câu hỏi và danh sách sự kiện in ra.
  - Nếu ở một câu, ô mới lấy về đúng danh sách sự kiện như ô nguồn thì dòng đầu ra được chép nguyên từ ô nguồn. Ô nguồn của "chỉ quyền" mức L là A2 mức L; ô nguồn của "chỉ as-of" là A0.
  - Vết truy hồi của dòng chép ghi `reused_from`.
  - Trước khi chép, runner tái lập vết truy hồi đã lưu của A2 lượt 2: khớp cả 1.500 câu × 3 mức.
- **Số lượt sinh mới:** 351 / 346 / 324 lượt cho "chỉ quyền" và 363 lượt cho "chỉ as-of", tổng 1.384 lượt, mất 111,6 phút. Các lượt chạy xen kẽ từng câu, xoay vòng thứ tự như lượt 2. Còn 4.616 lượt được chép.
- **Kiểm tra việc chép:** sinh lại 100 cặp (ô, câu) đã chép, chọn ngẫu nhiên với hạt giống 42. Cả 100/100 trùng từng byte (`a2/verify_reuse.jsonl`).
- **Không dùng độ trễ của bốn ô này để so sánh.** Độ trễ của dòng chép là độ trễ đo ở ô nguồn, trong lượt 2.
- **Ô tắt/tắt là A0, truy hồi bằng `KGEventIndex`;** ba ô còn lại truy hồi trên đồ thị Postgres. Ô "chỉ as-of" khác A0 ở 12 câu không nêu năm, chỉ vì 654 dòng không nạp được. Trên 12 câu đó số câu đúng bằng nhau (1 và 1), nên ΔT không lệch vì nguồn này.

## Cần quyết trước khi chốt

1. **Huy quyết có giữ luật quy năm không.** Nếu giữ, mọi báo cáo rò rỉ phải kèm bảng phơi nhiễm ở trên. Nếu không, số rò rỉ chính thức sẽ cho thấy A2 gần như không hơn A0 ở mức loose (+0,87 điểm), trong khi thực tế phơi nhiễm của A2 bằng 0.
   - Một hướng sửa: chỉ tính năm là rò rỉ khi không có sự kiện được phép nào hỗ trợ năm đó.
   - Sửa luật thì phải chạy lại A1 (khoảng 15 giây mỗi mức) và chấm lại cả 15 ô: 9 ô lượt 2 và 6 ô 2×2 (khoảng 12 phút khi máy rảnh bộ nhớ). **Không cần sinh lại.**
2. **Huy duyệt dòng prompt** ở `a0/generative_qa.py:57`.
   - So với lượt 1, Hits@1 của A0 giảm từ 21,67% xuống 20,93%.
   - Lượt 2 đổi đồng thời prompt, máy và phiên bản torch, nên không tách riêng được tác động của từng thứ.
3. **Huy chấm lại và commit** theo phiếu, gồm cả bốn ô 2×2 mới.
4. **Bất thường độ chặt không đơn điệu vẫn còn.** Rò rỉ của A0 ở mức medium (6,67%) thấp hơn cả loose (9,93%) lẫn strict (10,33%). Chưa rõ nguyên nhân; có thể nằm ở bộ sinh vai trò `permission/generator.py`.

## Giới hạn đã biết

- **654 dòng `full.txt` không nạp được vào lược đồ của A2:** 652 dòng có khoảng thời gian rỗng (start > end) và 2 dòng tự trỏ. Chúng làm ngữ cảnh A2 khác ngữ cảnh lý tưởng ở 12 / 9 / 10 câu.
- **Hits@1 chấm trên gold đầy đủ, không tính tới quyền.** Ở những câu mà đáp án chỉ suy ra được từ sự kiện ngoài quyền, việc A1 và A2 không trả lời được là hành vi đúng.

## Tái lập

```sh
uv run --extra gen python scripts/run_interleaved.py --out-dir results/round2   # A0 + A2 x3, ~7,7 giờ trên M5
for L in loose medium strict; do
  uv run python scripts/run_a1.py --tightness $L --generations results/round2/a0/outputs_A0.jsonl \
      --permission-file permission/output/permissions_$L.jsonl --out-dir results/round2/a1
done
# chấm: A0 (không cờ), A1 (--permission), A2 (--permission --asof), mỗi mức:
#   scripts/evaluate_outputs.py --outputs ... --branch B --tightness L --permission-file ... \
#       --run-metadata ... --out-dir results/round2/evaluated/L
uv run python scripts/summarize_round.py --evaluated results/round2/evaluated --output results/round2/summary_A0_A1_A2.json

# Bảng 2×2: bốn ô mới (~1,9 giờ), chép từ lượt 2 ở câu có prompt trùng từng byte
uv run --extra gen python scripts/run_ablation.py --out-dir results/round2 --reuse-from results/round2 --verify-reuse 100
# chấm: A2-perm-only (--permission) ở mức của nó; A2-asof-only (--asof) ở cả ba mức
E=results/round2/evaluated
uv run python scripts/summarize_experiment.py --a0 $E/loose/detailed_A0.json \
    --asof-only $E/loose/detailed_A2-asof-only.json \
    $(for L in loose medium strict; do echo --permission-$L $E/$L/detailed_A2-perm-only.json --both-$L $E/$L/detailed_A2.json; done) \
    --output results/round2/experiment_2x2.json
```

Lượt này được sinh bằng runner phiên bản cũ, vốn ghi chung một file. Sau đó file được tách thành `outputs_A2_*.jsonl` (đúng 5 trường của Output Contract) và `context_A2_*.jsonl` (vết truy hồi); ghép hai file lại khớp từng byte với bản gốc. Từ nay runner ghi thẳng ra hai file như vậy.
