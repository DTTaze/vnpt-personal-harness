# Thử nghiệm harness

## 2026-12-25 · Xác minh 6/6 example với 0.16.0

Lượt `codex-harness-v16-verify` đạt **1,0000 ở cả 6 example trong cùng một job**, so với **0,51190** trung bình và **3/6** ở thí nghiệm 0.11.0. Checksum của cả sáu task trùng với lượt 0.11.0. Harbor không ghi lỗi thực thi hay lần thử lại trial. Harness tự gọi lại gateway một lần ở D4 và một lần ở D5. Job mất 22 phút 12 giây, gồm dựng môi trường và chấm. [Kết quả job](.harness-runs/codex-harness-v16-verify/result.json)

MinimalAgent 0.16.0 chạy tuần tự với V Swift bật suy luận, chuyển sang V Pro theo tiến độ. V Pro dùng mức `medium` hoặc `low` tùy giai đoạn. Harness có thể tắt suy luận khi phục hồi sau phản hồi bị cắt hoặc hết thời gian chờ. Mỗi task có tối đa 24 yêu cầu model, tính cả lần gọi lại, và giới hạn 600 giây cho pha agent. Lệnh tái lập nằm trong README. [Cấu hình chạy](README.md#chạy-toàn-bộ-example)

| Example | Điểm 0.11.0 → 0.16.0 | Pha agent 0.11.0 → 0.16.0 (giây) | Cả trial 0.16.0 (giây) | Lượt Swift / Pro |
| --- | ---: | ---: | ---: | ---: |
| D1 · Tra cứu doanh số | 1,0000 → 1,0000 | 222,6 → 232,0 | 264,4 | 4 / 9 |
| D2 · Tra nhiều mã | 1,0000 → 1,0000 | 64,5 → 67,8 | 95,1 | 3 / 3 |
| D3 · Chuyển dữ liệu cũ | 0,0000 → 1,0000 | 110,8 → 138,5 | 166,3 | 3 / 6 |
| D4 · Tổng tiền hóa đơn | 0,0000 → 1,0000 | 145,6 → 343,6 | 374,3 | 1 / 21 |
| D5 · Xếp lịch phỏng vấn | 0,0714 → 1,0000 | 188,8 → 186,7 | 223,4 | 3 / 9 |
| D6 · Hủy đổi đơn | 1,0000 → 1,0000 | 134,8 → 162,0 | 207,2 | 3 / 10 |

- D3 dùng công cụ so bảng mã ở lượt 2, hoàn tất trong 9 yêu cầu và kiểm tra được cả CSV lẫn JSON. Agent ghi tệp qua công cụ sẵn có. Nhánh buộc gọi `write_outputs` khi khảo sát bị lặp đã qua kiểm thử cục bộ và không được kích hoạt trong lượt này. [Trajectory D3](.harness-runs/codex-harness-v16-verify/d3.chuyen-du-lieu-cu.s0004__Ev2zH8C/agent/trajectory.json)
- D4 tiếp tục sau một timeout gateway, dùng vùng ảnh phóng to và OCR. Bài này cần 22 yêu cầu và có pha agent dài nhất, 343,6 giây. [Trajectory D4](.harness-runs/codex-harness-v16-verify/d4.tong-tien-hoa-don.s0008__2UN69B7/agent/trajectory.json)
- D5 tải tệp đính kèm bằng phiên của nhiệm vụ, kiểm tra lịch và xác nhận các thư đã gửi. D6 giữ tài liệu ngắn trong ngữ cảnh và ghi mã lý do từ chính sách. [Trajectory D5](.harness-runs/codex-harness-v16-verify/d5.xep-lich-phong-van.s0001__xteCcm5/agent/trajectory.json) · [Trajectory D6](.harness-runs/codex-harness-v16-verify/d6.huy-doi-don.s0002__5M3WyBY/agent/trajectory.json)

## 2026-12-25 · Hồi quy giữ tài liệu quy tắc với 0.15.0

Lượt `codex-harness-v15-verify` có **5/6 example đạt 1,0**, trung bình **0,83333**. D6 đạt lại 1,0 trong 146,6 giây. D3 giải mã được dữ liệu nhưng lặp nguyên lệnh in mẫu từ lượt 15 đến lượt 24, nên kết thúc khi cả hai tệp đích còn thiếu. Job hoàn thành trong 23 phút 9 giây, không có lỗi thực thi Harbor hay lần thử lại. Bản 0.16.0 chặn lệnh khảo sát vừa chạy thành công nếu workflow xử lý tệp vẫn thiếu đầu ra, rồi chuyển sang công cụ ghi và kiểm tra tệp. [Kết quả job](.harness-runs/codex-harness-v15-verify/result.json) · [Trajectory D3](.harness-runs/codex-harness-v15-verify/d3.chuyen-du-lieu-cu.s0004__S5e6Z4o/agent/trajectory.json)

## 2026-12-25 · Xác minh toàn bộ example với 0.14.0

Lượt `codex-harness-v14-verify` đạt **5/6 example ở mức 1,0**, trung bình **0,88888**. Harbor tự thử lại D3 trong cùng job sau lỗi gateway. Sáu kết quả được ghi nhận không có lỗi thực thi. Job mất 29 phút 42 giây. [Kết quả job](.harness-runs/codex-harness-v14-verify/result.json)

| Example | Điểm | Pha agent của lượt được chấm (giây) | Yêu cầu model |
| --- | ---: | ---: | ---: |
| D1 · Tra cứu doanh số | 1,0000 | 331,7 | 17 |
| D2 · Tra nhiều mã | 1,0000 | 58,2 | 5 |
| D3 · Chuyển dữ liệu cũ | 1,0000 | 357,6 | 17 |
| D4 · Tổng tiền hóa đơn | 1,0000 | 31,7 | 4 |
| D5 · Xếp lịch phỏng vấn | 1,0000 | 244,2 | 12 |
| D6 · Hủy đổi đơn | 0,3333 | 200,5 | 13 |

D6 rút gọn kết quả đọc tài liệu chính sách từ lượt 12, ngay trước khi ghi JSON với nhãn điều khoản ở trường mã lý do. Bản 0.15.0 ưu tiên giữ tài liệu quy tắc ngắn khi rút gọn và nhắc đối chiếu mã nguyên văn. Công cụ đọc văn bản cũng có thể so mẫu nhiều bảng mã trong một lượt, để giảm số lần thử riêng ở các bài chuyển mã. [Trajectory D6](.harness-runs/codex-harness-v14-verify/d6.huy-doi-don.s0002__3BwJUnq/agent/trajectory.json)

## 2026-12-25 · Hồi quy chuyển dữ liệu và ảnh hóa đơn

Lượt `codex-harness-v13-d3-d4` chạy MinimalAgent 0.13.0 trên hai bài còn dưới 1 ở lần chẩn đoán. Cả hai đạt 1,0, không có lỗi thực thi Harbor. Model, số lượt tối đa và chế độ chạy tuần tự giống lần chẩn đoán. Runner dùng bảng giá LiteLLM đi kèm bằng `LITELLM_LOCAL_MODEL_COST_MAP=True`.

| Example | Điểm | Pha agent (giây) | Yêu cầu model | Lần gọi lại gateway trong agent |
| --- | ---: | ---: | ---: | ---: |
| D3 · Chuyển dữ liệu cũ | 1,0000 | 577,8 | 20 | 1 |
| D4 · Tổng tiền hóa đơn | 1,0000 | 179,0 | 6 | 1 |

- D3 phục hồi được sau phản hồi bị cắt bằng cách tắt suy luận cho yêu cầu kế tiếp. Agent vẫn mất thời gian thử riêng nhiều bảng mã trước khi ghi đủ hai tệp. [Trajectory D3](.harness-runs/codex-harness-v13-d3-d4/d3.chuyen-du-lieu-cu.s0004__vKEB4GU/agent/trajectory.json)
- D4 OCR vùng đã phóng to để đọc ngày bán, rồi đối chiếu số lượng và thành tiền từng dòng với tổng in trên ảnh. [Trajectory D4](.harness-runs/codex-harness-v13-d3-d4/d4.tong-tien-hoa-don.s0008__cvNgAAR/agent/trajectory.json)

[Kết quả job hồi quy](.harness-runs/codex-harness-v13-d3-d4/result.json)

## 2026-12-25 · Điều phối theo kết quả công cụ

Lượt chẩn đoán `codex-harness-v12-examples` đạt trung bình **0,69445**, với **4/6 example đạt 1,0**. Harbor chấm đủ sáu task, không có lỗi thực thi hay lần thử lại. Tổng thời gian job là 31 phút 26 giây, gồm dựng môi trường và chấm. [Kết quả job](.harness-runs/codex-harness-v12-examples/result.json)

MinimalAgent 0.12.0 chạy tuần tự với V Swift bật suy luận, V Pro ở mức `medium` sau khi chuyển giao, tối đa 24 yêu cầu mỗi task và 600 giây cho pha agent. Bảng đối chiếu cùng tập example ở mục dưới.

| Example | Điểm 0.11.0 | Điểm 0.12.0 | Pha agent 0.11.0 → 0.12.0 (giây) | Lượt Swift / Pro |
| --- | ---: | ---: | ---: | ---: |
| D1 · Tra cứu doanh số | 1,0000 | 1,0000 | 222,6 → 440,7 | 4 / 13 |
| D2 · Tra nhiều mã | 1,0000 | 1,0000 | 64,5 → 70,3 | 3 / 4 |
| D3 · Chuyển dữ liệu cũ | 0,0000 | 0,0000 | 110,8 → 359,7 | 3 / 7 |
| D4 · Tổng tiền hóa đơn | 0,0000 | 0,1667 | 145,6 → 365,9 | 1 / 23 |
| D5 · Xếp lịch phỏng vấn | 0,0714 | 1,0000 | 188,8 → 237,4 | 3 / 7 |
| D6 · Hủy đổi đơn | 1,0000 | 1,0000 | 134,8 → 112,5 | 5 / 2 |

- D1 giữ kết quả sau khi đối soát các bản ghi chuyển kỳ. Agent tiếp tục kiểm tra sau lần ghi đầu và cần 17 lượt. D2 chạy lại script sau lỗi import `openpyxl`, rồi mở lại bảng tính để kiểm tra. D6 hoàn thành các cập nhật và tệp báo cáo trong bảy lượt. [D1](.harness-runs/codex-harness-v12-examples/d1.tra-cuu-doanh-so.s0001__PVj9UTK/agent/trajectory.json) · [D2](.harness-runs/codex-harness-v12-examples/d2.tra-nhieu-ma.s0004__8zgxjh9/agent/trajectory.json) · [D6](.harness-runs/codex-harness-v12-examples/d6.huy-doi-don.s0002__w7WKV4W/agent/trajectory.json)
- D3 đọc nguồn theo nhóm rồi trích bảng mã bằng `pdftotext`. Hai phản hồi liên tiếp chạm trần 8.192 token trước khi phát lệnh ghi, nên vẫn thiếu cả CSV lẫn JSON. [D3](.harness-runs/codex-harness-v12-examples/d3.chuyen-du-lieu-cu.s0004__XdvapqF/agent/trajectory.json)
- D4 tạo CSV ở lượt 7. Nhiều lượt sau xem lại các vùng ảnh gần nhau. Kết quả cuối chỉ đúng trường tổng tiền. [D4](.harness-runs/codex-harness-v12-examples/d4.tong-tien-hoa-don.s0008__KkkW9AQ/agent/trajectory.json)
- D5 tải PDF bằng công cụ web có cookie ở lượt 4, ghi cả hai JSON ở lượt 7, gửi ba thư ở lượt 8 và kiểm tra hộp thư đã gửi ở lượt 9. [D5](.harness-runs/codex-harness-v12-examples/d5.xep-lich-phong-van.s0001__MfJs6LX/agent/trajectory.json)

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
