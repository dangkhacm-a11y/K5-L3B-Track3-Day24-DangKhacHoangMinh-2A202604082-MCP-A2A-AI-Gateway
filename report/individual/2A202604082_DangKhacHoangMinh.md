# Báo cáo Day 24 · Track 3 · Dang Khac Hoang Minh · 2A202604082

Fork: chưa ghi URL fork.

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: chưa commit; commit báo cáo này trước khi chạy thí nghiệm `fault=...`.

| Điều kiện | Dự đoán `retries` | Dự đoán `fallback_cases` | Vì sao |
|---|---|---|---|
| `fault=0` | 0 | 0 | Lần chạy `dev` có 561 logical requests và 0 retries; không tiêm lỗi thì dự đoán không cần retry hoặc fallback. |
| `fault=0.05` | 30 | 0 | Với khoảng 561 requests, kỳ vọng retry xấp xỉ 561 × (0.05 + 0.05²) ≈ 30; xác suất lỗi cả 3 lần của một request là 0.05³, nên dự đoán trung bình dưới 1 fallback. |
| `fault=0.2` | 135 | 5 | Với khoảng 561 requests, kỳ vọng retry xấp xỉ 561 × (0.2 + 0.2²) ≈ 135; xác suất lỗi cả 3 lần là 0.2³, tương đương khoảng 4.5 fallback. |

Sau khi chạy: chưa có kết quả thí nghiệm để đối chiếu. Các con số trên là dự đoán, không phải số đo; độ lệch ngẫu nhiên có thể xảy ra vì fault được lấy mẫu riêng ở từng lần gọi server.


## 1. Thí nghiệm độ bền

Số lấy từ `results/runs.csv` (cột `note`, `requests`, `server_calls`, `retries`, `failures`,
`fallback_cases`).

| `note` | `workflow_sha` | `requests` | `server_calls` | `retries` | `failures` | `fallback_cases` |
|---|---|---|---|---|---|---|
| `fault=0` | <điền> | <điền> | <điền> | <điền> | <điền> | <điền> |
| `fault=0.05` | <điền> | <điền> | <điền> | <điền> | <điền> | <điền> |
| `fault=0.2` | <điền> | <điền> | <điền> | <điền> | <điền> | <điền> |

Giải thích bằng số (nêu metric và điều kiện cho mọi so sánh):

- Retry che được lỗi tới mức `fault` nào? <điền>
- Vì sao `server_calls` lớn hơn `requests` khi có lỗi, và lớn hơn bao nhiêu? <điền>
- Case nào bị fallback ở `fault=0.2`, và điều đó ảnh hưởng gì tới kết luận của case? <điền>

## 2. Naive so với resilient (`day24 simulate`)

<điền bảng kết quả `day24 simulate`>

Một kịch bản naive crash hoặc gọi trùng, và cơ chế nào trong `resilience.py` sửa nó: <điền>

## 3. Phân tích 3 case

Mỗi case: lời khách nói gì, agent nào gọi tool nào, `evidence_ref` nào, kết luận và confidence.

### 3.1 Một case `insufficient_evidence`

<điền case_id và phân tích>

### 3.2 Một case có `data_conflicts`

<điền case_id và phân tích>

### 3.3 Một case bạn làm sai hoặc không chắc

<điền case_id, vì sao sai hoặc không chắc, sẽ sửa thế nào>

## 4. Giới hạn

Bài là **mô phỏng**. Với mỗi phần, nêu một hệ quả cụ thể cho kết luận của bạn:

| Phần mô phỏng | Hệ quả cho kết luận |
|---|---|
| Dữ liệu theo cấu trúc Olist, có tình huống được tiêm thêm | <điền> |
| Lời khiếu nại sinh từ mẫu câu | <điền> |
| Gateway chạy local, lỗi tiêm ngẫu nhiên theo `--fault-rate` | <điền> |
| Chấm bằng scorer so với đáp án có sẵn | <điền> |

## 5. Ghi nhận hỗ trợ

AI đã dùng (công cụ, cho phần nào), tài liệu đã đọc, người đã trao đổi:

<điền>

## 6. Bonus (nếu làm)

<điền: bài nào, thư mục `advanced/...`, cách chạy, ảnh chụp hoặc GIF, test>
