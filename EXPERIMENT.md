# Thử nghiệm harness

## 2026-12-25 · V Swift và V Pro trên sáu example

Điểm verifier trung bình tăng từ **0,20555 lên 0,51190**. Số bài đạt 1,0 tăng từ **1/6 lên 3/6**. Harbor hoàn tất cả sáu lượt chấm, với 0 lỗi thực thi và 0 lần thử lại. [Kết quả job](kit/jobs/harness-v11-examples-swift-pro-16/result.json)

### Cấu hình

- `MinimalAgent` 0.11.0 chạy tuần tự, tối đa 16 lượt gọi model mỗi bài. V Swift bắt đầu mỗi lượt chạy. V Pro tiếp quản khi agent chuyển sang lập quy tắc, viết script JSON hoặc đối soát đầu ra. Số lượt trong bảng là số yêu cầu thực tế theo model.
- Baseline dùng V Swift và các công cụ đọc tệp ở cùng giới hạn 16 lượt. Điểm baseline D1 lấy từ lượt chạy riêng sau lỗi gateway. Checksum của cả sáu task trùng giữa hai cấu hình. [Baseline](BASELINE.md#so-sánh-harness-có-công-cụ-đọc-tệp-ở-16-lượt) · [Job baseline](kit/jobs/file-tools-turns-16/result.json) · [Baseline D1](kit/jobs/file-tools-turns-16-retry-d1/result.json)

Chạy từ thư mục `kit/`, với V Swift đứng đầu `VNPTAI_MODELS` và V Pro có trong danh sách model của đội.

```bash
track2 run -p tasks/examples \
  --agent-import-path personal_harness.minimal_harness:MinimalAgent \
  -n 1 --ak max_turns=16 \
  --ak specialist_model=vnptai-hackathon-2026/v-pro \
  --job-name harness-v11-examples-swift-pro-16
```

### Kết quả verifier

| Example | Baseline | V Swift + V Pro | Chênh lệch | Lượt Swift / Pro | Tổng token mới | Pha agent mới |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `d1.tra-cuu-doanh-so.s0001` | 0,0000 | [1,0000](kit/jobs/harness-v11-examples-swift-pro-16/d1.tra-cuu-doanh-so.s0001__2kTbqc8/verifier/checks.json) | +1,0000 | 4 / 9 | 156.130 | 222,6 giây |
| `d2.tra-nhieu-ma.s0004` | 1,0000 | [1,0000](kit/jobs/harness-v11-examples-swift-pro-16/d2.tra-nhieu-ma.s0004__d5h53LL/verifier/checks.json) | 0,0000 | 6 / 2 | 39.781 | 64,5 giây |
| `d3.chuyen-du-lieu-cu.s0004` | 0,0000 | [0,0000](kit/jobs/harness-v11-examples-swift-pro-16/d3.chuyen-du-lieu-cu.s0004__Rc5XyPt/verifier/checks.json) | 0,0000 | 16 / 0 | 144.239 | 110,8 giây |
| `d4.tong-tien-hoa-don.s0008` | 0,0000 | [0,0000](kit/jobs/harness-v11-examples-swift-pro-16/d4.tong-tien-hoa-don.s0008__iwBXoaR/verifier/checks.json) | 0,0000 | 16 / 0 | 82.193 | 145,6 giây |
| `d5.xep-lich-phong-van.s0001` | 0,0000 | [0,0714](kit/jobs/harness-v11-examples-swift-pro-16/d5.xep-lich-phong-van.s0001__oQsRBXK/verifier/checks.json) | +0,0714 | 6 / 10 | 234.445 | 188,8 giây |
| `d6.huy-doi-don.s0002` | 0,2333 | [1,0000](kit/jobs/harness-v11-examples-swift-pro-16/d6.huy-doi-don.s0002__q9PmMTG/verifier/checks.json) | +0,7667 | 5 / 7 | 91.757 | 134,8 giây |
| **Trung bình** | **0,20555** | **0,51190** | **+0,30635** | | | |

Job mới mất **25 phút 58 giây**, tính cả dựng môi trường và chạy verifier. Tổng token đầu vào và đầu ra là **748.545**, giảm khoảng **3,1%** so với **772.311** của baseline.

### Trajectory các bài dưới 1,0

- **D3 · Chuyển dữ liệu cũ.** Lượt 7–9 đọc bảng ánh xạ mã. Lượt 13–16 thử giải mã và in dữ liệu đã xử lý. Agent hết ngân sách với cả `data_import.csv` và `answer.json` còn thiếu. Điều kiện chuyển sang V Pro chưa được kích hoạt. [Trajectory D3](kit/jobs/harness-v11-examples-swift-pro-16/d3.chuyen-du-lieu-cu.s0004__Rc5XyPt/agent/trajectory.json)
- **D4 · Tổng tiền hóa đơn.** OCR nhận ra tổng tiền thanh toán. Agent tiếp tục thử các vùng ảnh và cấu hình OCR để đọc ngày và số lượng, rồi hết 16 lượt trước khi ghi `ket_qua.csv`. Điều kiện chuyển sang V Pro chưa được kích hoạt. [Trajectory D4](kit/jobs/harness-v11-examples-swift-pro-16/d4.tong-tien-hoa-don.s0008__iwBXoaR/agent/trajectory.json)
- **D5 · Xếp lịch phỏng vấn.** Agent ghi cả `lich_phong_van.json` và `answer.json`. Sau khi chuyển sang V Pro, agent sửa cách gửi cookie và đọc được PDF đính kèm ở lượt 11–12. Verifier xác nhận lịch UV-01 đúng, lịch UV-02 và UV-03 sai ngày hoặc giờ, và không có thư trả lời nào được ghi nhận. [Trajectory D5](kit/jobs/harness-v11-examples-swift-pro-16/d5.xep-lich-phong-van.s0001__oQsRBXK/agent/trajectory.json)

Mỗi bài có một lượt chấm hợp lệ trong cấu hình mới. D1 có thêm một lượt chạy riêng cùng cấu hình và cũng đạt 1,0. [Lượt D1 riêng](kit/jobs/harness-v11-d1-specialist-finish-16/result.json)
