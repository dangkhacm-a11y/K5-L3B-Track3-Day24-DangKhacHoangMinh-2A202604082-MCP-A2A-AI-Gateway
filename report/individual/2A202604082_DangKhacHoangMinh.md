# Báo cáo Day 24 · Track 3 · Dang Khac Hoang Minh · 2A202604082

Fork: chưa ghi URL fork.

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: `b0db044` (đã commit trước các lần chạy `fault=...`).

| Điều kiện | Dự đoán `retries` | Dự đoán `fallback_cases` | Vì sao |
|---|---|---|---|
| `fault=0` | 0 | 0 | Lần chạy `dev` có 561 logical requests và 0 retries; không tiêm lỗi thì dự đoán không cần retry hoặc fallback. |
| `fault=0.05` | 30 | 0 | Với khoảng 561 requests, kỳ vọng retry xấp xỉ 561 × (0.05 + 0.05²) ≈ 30; xác suất lỗi cả 3 lần của một request là 0.05³, nên dự đoán trung bình dưới 1 fallback. |
| `fault=0.2` | 135 | 5 | Với khoảng 561 requests, kỳ vọng retry xấp xỉ 561 × (0.2 + 0.2²) ≈ 135; xác suất lỗi cả 3 lần là 0.2³, tương đương khoảng 4.5 fallback. |

Đối chiếu sau khi chạy: `fault=0` đạt đúng dự đoán (0 retries, 0 fallback). Ở `fault=0.05`, thực tế có 29 retries và 0 fallback, gần dự đoán 30/0. Ở `fault=0.2`, thực tế có 139 retries (cao hơn dự đoán 135 là 4) và 0 `fallback_cases` theo CSV (thấp hơn dự đoán 5). Fault được lấy mẫu độc lập nên số retries dao động; ngoài ra `fallback_cases` chỉ đếm lỗi thoát tới CLI, còn workflow dùng `try_call` để tự hạ cấp khi một nguồn cạn retry.


## 1. Thí nghiệm độ bền

Số lấy từ `results/runs.csv` (cột `note`, `requests`, `server_calls`, `retries`, `failures`,
`fallback_cases`).

| `note` | `workflow_sha` | `requests` | `server_calls` | `retries` | `failures` | `fallback_cases` |
|---|---|---|---|---|---|---|
| `fault=0` | `b8f201641cab` | 561 | 561 | 0 | 0 | 0 |
| `fault=0.05` | `b8f201641cab` | 561 | 590 | 29 | 0 | 0 |
| `fault=0.2` | `b8f201641cab` | 539 | 678 | 139 | 9 | 0 |

Giải thích bằng số (nêu metric và điều kiện cho mọi so sánh):

- Ở cả ba mức đã chạy, CSV ghi `fallback_cases=0`; tại `fault=0.2`, gateway vẫn ghi nhận 9 lỗi transient đã hết lượt retry (`failures=9`). `try_call` giúp lỗi nguồn không làm CLI dừng, nhưng case thiếu nguồn thiết yếu được hạ cấp để tránh kết luận dựa trên dữ liệu không có.
- `server_calls` vượt `requests` vì các lần retry cũng gọi server. Chênh lệch là 0 ở `fault=0`, 29 ở `fault=0.05` (590−561), và 139 ở `fault=0.2` (678−539); với điều kiện cuối, 139 lần retry đều làm tăng số server call. `requests` giảm từ 561 xuống 539 vì một số case dừng luồng khi nguồn thiết yếu không sẵn sàng.
- Cột `fallback_cases` của lần `fault=0.2` là 0, tức không có exception thoát lên fallback cấp CLI. Trace ghi nguồn không sẵn sàng ở `L3A_MOCK_012`, `013`, `021`, `050`, `054`, `059`, `074`, `088`, `095`; các case cần nguồn đó được xử lý bằng nhánh hạ cấp/điều tra, nên không nên xem số 0 này là bằng chứng mọi kết luận đều đủ dữ liệu.

## 2. Naive so với resilient (`day24 simulate`)

| Kịch bản | Naive | Calls | Resilient | Calls | Retries | Dedup | Ghi chú |
|---|---:|---:|---|---:|---:|---:|---|
| `happy_path` | OK | 4 | OK | 4 | 0 | 0 | Đường đi bình thường |
| `transient_timeout` | CRASH | 2 | OK | 3 | 1 | 0 | Retry sau timeout |
| `server_503_twice` | CRASH | 1 | OK | 4 | 2 | 0 | Retry hai lần sau 503 |
| `hung_call` | OK | 2 | OK | 3 | 1 | 0 | Timeout có giới hạn rồi retry |
| `full_outage` | CRASH | 2 | FALLBACK | 4 | 2 | 0 | Hạ cấp `insufficient_evidence` |
| `not_found` | CRASH | 1 | FALLBACK | 1 | 0 | 0 | Lỗi vĩnh viễn, không retry |
| `bad_response` | CRASH | 2 | FALLBACK | 2 | 0 | 0 | Từ chối evidence sai hợp đồng |
| `duplicate_calls` | OK | 5 | OK | 2 | 0 | 3 | Cache/gộp 3 lời gọi trùng |
| `llm_primary_down` | CRASH | 1 | OK | 1 | 0 | 0 | Chuyển sang provider phụ |
| `llm_bad_json` | CRASH | 1 | OK | 1 | 0 | 0 | JSON lỗi, failover provider phụ |
| `llm_all_down` | CRASH | 1 | FALLBACK | 1 | 0 | 0 | Dùng rule fallback |

Ví dụ, `server_503_twice` làm naive crash sau 1 call; resilient hoàn tất với 4 calls và 2 retries. `RetryPolicy` giới hạn số lần thử, còn `classify()` nhận diện lỗi 503 là transient. Ở `duplicate_calls`, idempotency cache và chia sẻ lời gọi đang chạy giảm từ 5 xuống 2 calls, dedup 3.

## 3. Phân tích 3 case

Mỗi case: lời khách nói gì, agent nào gọi tool nào, `evidence_ref` nào, kết luận và confidence.

### 3.1 Một case `insufficient_evidence`

`L3A_MOCK_007`: khách báo đã trả tiền nhưng không nói được trạng thái đơn. Order agent gọi `get_order`; MCP trả evidence `found=false` với ref `ev_MOCK_OBeYOTK7dqdhsjGO1rNy11E-Sm-22cwo`. Không có dữ liệu order để kiểm tra payments hay shipment, nên kết luận `insufficient_evidence`, `needs_investigation`, confidence 0.2 và không đề xuất hoàn tiền. Đây là trường hợp thiếu evidence thực sự, khác với việc lấy lời khách làm dữ kiện.

### 3.2 Một case có `data_conflicts`

`L3A_MOCK_022`: khách nói đơn đến trễ 11 ngày và yêu cầu bồi thường. Order, item, payment, shipment và refund agents lần lượt gọi `get_order`, `get_order_items`, `get_payments`, `get_shipment`, `get_refunds`; policy agent gọi `get_policy`. Output phân loại `late_delivery_seller` với confidence 0.88. Hai nguồn `order` và `shipment` mâu thuẫn ở `delivered_at`; policy chọn `shipment` (`POLICY_PREFERRED_SOURCE`). Bảy ref được trích dẫn trong output và trace, gồm `ev_MOCK_TJk34kQ6vHWaP3odp_GiHxAOwUYaWZso`, `ev_MOCK_cqZfgvTN1e_ur9hNum7CrHYaBf8fM1A1`, `ev_MOCK_qHcbfoWxz6FIJTbzPB78j5yl9uWdJFrt`, `ev_MOCK_xiS5pdr5wdaeEtd_7nkwVKdydWGgSAAM`, `ev_MOCK_JFNUPTFlkYPuVAYnRzqgkR2lGB2cAScC`, `ev_MOCK_9UF0HnAYt6HjOlAJfYw6mFtbBzhukXFb`, `ev_MOCK_zBz32WnWSDXySU2pbV2IhoZgEBO94I9a`.

### 3.3 Một case bạn làm sai hoặc không chắc

`L3A_MOCK_001`: khách nói đơn bị hủy nhưng vẫn bị thu R$56.47. Các agent đã thu thập order, item, payment, shipment, refund và policy evidence; output hiện lại hạ cấp thành `insufficient_evidence` với confidence 0.2 vì bộ trích `refund_amount_brl` trong policy không nhận diện được cấu trúc policy thực tế (`POLICY_HAS_NO_REFUND_AMOUNT`). Sáu ref được lưu trong output: `ev_MOCK_HijmZW0Lt_Bv8UEANf-MkGlZ0ku7w4Tn`, `ev_MOCK_Jqm5FCA4Z-cmxF5R2RqXOsQMS3KPDl2n`, `ev_MOCK_6_YVBBk2lzl2iFmunkeX2jKldJCUHJLx`, `ev_MOCK_swEGwUVXtHpU_3cs8hlZaftXvcZqnZC0`, `ev_MOCK_vKpMGpVt36adWdXs0zL9hK6W1Gefqz9t`, `ev_MOCK_q4Ez7srUtLo5ADagN9SYVELt7LyTXgme`. Đây là lỗi implementation, không phải bằng chứng nguồn thiếu; cần điều chỉnh parser theo policy evidence và chạy lại trước khi coi output là kết luận nghiệp vụ.

## 4. Giới hạn

Bài là **mô phỏng**. Với mỗi phần, nêu một hệ quả cụ thể cho kết luận của bạn:

| Phần mô phỏng | Hệ quả cho kết luận |
|---|---|
| Dữ liệu theo cấu trúc Olist, có tình huống được tiêm thêm | Các kết quả thanh toán/refund nhân tạo không đại diện đầy đủ cho sàn đang vận hành; kết luận chỉ áp dụng cho bộ case này. |
| Lời khiếu nại sinh từ mẫu câu | Cách diễn đạt ít đa dạng nên kết quả phân loại không chứng minh xử lý tốt lời nhắn tự nhiên hoặc đa ngôn ngữ. |
| Gateway chạy local, lỗi tiêm ngẫu nhiên theo `--fault-rate` | `fault=0.2` tạo 9 lỗi transient trong lần chạy này; một lần chạy không đủ để suy ra độ sẵn sàng dài hạn. |
| Chấm bằng scorer so với đáp án có sẵn | Điểm phản ánh độ khớp với nhãn đã phát hành, không phải đánh giá của nhân viên chăm sóc khách hàng thật. |

## 5. Ghi nhận hỗ trợ

AI đã dùng: Codex hỗ trợ đọc repo, triển khai workflow, điền architecture/report và tổng hợp số liệu từ `results/runs.csv`/`day24 simulate`. Tài liệu đã đọc: `README.md`, `CHECKPOINTS.md`, `RULES.md`, `RUBRIC.md`, `docs/GUIDE.md`, `docs/resilience.md` và schema output. Trao đổi: chủ repo cung cấp yêu cầu và kết quả chạy; không có trao đổi với học viên khác.

## 6. Bonus (nếu làm)

Không thực hiện bonus MCP Apps hoặc AG-UI.
