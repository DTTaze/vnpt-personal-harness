# Thử nghiệm harness

## 2026-12-25 · Baseline public nhóm Hàng hóa và kho

MinimalAgent 0.16.0 đạt **1 điểm local ở 3/16 task**. Có 12 task sai hoặc thiếu đầu ra. Task nhập kho `s0105` gặp `APITimeoutError` ở cả hai lượt và chưa có điểm. Baseline dùng lại chín lượt đã lưu có cùng phiên bản agent, checksum task, cấu hình V Swift và V Pro bổ trợ, tối đa 24 yêu cầu model và một task mỗi lần. Bảy task còn lại chạy bằng snapshot mã 0.16.0. [Điểm local theo ground truth](.harness-runs/local/inventory-baseline-v016-parallel-eval/score.json)

- Các lượt cập nhật web thường bị buộc gọi công cụ ghi JSON khi mới đọc nguồn. `d1.cap-nhat-gia-hang-loat.s0103` gọi `build_json` 20 lần và kết thúc khi cả trạng thái ứng dụng lẫn báo cáo còn thiếu.
- Ở `d1.nhap-kho-theo-giao-hang.s0105`, hai lượt OCR tài liệu có lớp chữ mất khoảng 57 giây. Lượt chạy lại ghi nhận ba timeout gateway và dừng sau 594,6 giây. Trong các lần thử baseline đã đọc trajectory, không ghi nhận lỗi 429.
- `d4.doi-chieu-nhap-kho.s0100` đạt 1 điểm với số tiền có dấu chấm ngăn nghìn. Ở `s0102`, agent thao tác lưu vào lượt cuối và snapshot ứng dụng chưa có trường nào được ghi.

### Kết quả nhóm với 0.17.0

0.17.0 đạt **1 điểm local ở 9/16 task**. Hai phần job có cùng checksum mã agent và cấu hình chạy tuần tự. Job đầu bị ngắt sau trial đầu tiên. Phần tiếp theo chạy 15 task còn lại. Cả hai báo cáo dùng cùng checksum ground truth và bộ quy tắc. [Điểm local 0.17.0](.harness-runs/local/inventory-v017-all/score.json)

| Task | 0.16.0 | 0.17.0 | 0.18.0 |
| --- | ---: | ---: | ---: |
| `d1.cap-nhat-gia-hang-loat.s0100` | 0 | 1 | 1 |
| `d1.cap-nhat-gia-hang-loat.s0101` | 0 | 1 | 1 |
| `d1.cap-nhat-gia-hang-loat.s0103` | 0 | 1 | 1 |
| `d1.cap-nhat-gia-hang-loat.s0117` | 1 | 1 | 1 |
| `d1.nhap-kho-theo-giao-hang.s0105` | Lỗi timeout | 0 | Lỗi timeout |
| `d1.nhap-kho-theo-giao-hang.s0106` | 0 | 1 | Lỗi timeout |
| `d1.nhap-kho-theo-giao-hang.s0111` | 0 | 1 | Lỗi timeout |
| `d1.nhap-kho-theo-giao-hang.s0112` | 0 | Lỗi timeout | Lỗi timeout |
| `d1.nhap-kho-theo-giao-hang.s0125` | 1 | 1 | 0 |
| `d1.dieu-chinh-ton-kho.s0100` | 0 | 0 | 1 |
| `d1.dieu-chinh-ton-kho.s0101` | 0 | 0 | Lỗi timeout |
| `d1.dieu-chinh-ton-kho.s0103` | 0 | 0 | Lỗi timeout |
| `d1.dieu-chinh-ton-kho.s0105` | 0 | 0 | 1 |
| `d1.dieu-chinh-ton-kho.s0106` | 0 | 0 | 1 |
| `d4.doi-chieu-nhap-kho.s0100` | 1 | 1 | Lỗi timeout |
| `d4.doi-chieu-nhap-kho.s0102` | 0 | 1 | 1 |

- Cả bốn task cập nhật giá đạt 1. Ở `s0100`, thời gian pha agent giảm từ 340,6 xuống 140,6 giây. Ở `s0101`, lượt V Pro thứ 17 hết thời gian chờ sau 60 giây. Lượt V Swift kế tiếp tạo script tính giá. Agent cập nhật và đọc lại trạng thái trước khi ghi JSON, hoàn tất trong 440,5 giây. [Trajectory s0101](.harness-runs/local/inventory-v017-cont/jobs/public/d1.cap-nhat-gia-hang-loat.s0101__FMBYFNJ/agent/trajectory.json)
- Cả năm lượt kiểm kê dừng ở 24 yêu cầu và thiếu JSON. `s0100` và `s0106` đã ghi đúng trạng thái. `s0101` đọc lại quy chế nhiều lần sau khi kết quả đọc đầu bị rút gọn. `s0103` có bảng số liệu đọc đúng từ ảnh nhưng script gửi thay đổi dùng danh sách điều chỉnh nhập lại. [Trajectory s0103](.harness-runs/local/inventory-v017-cont/jobs/public/d1.dieu-chinh-ton-kho.s0103__c5bH7a9/agent/trajectory.json)
- `s0125` giữ 1 sau khi hủy phiếu nhập sai và lập phiếu thay thế, theo quy trình của task. Hai task X11 đều có ba trường đã lưu đúng. `s0100` giảm từ 226,6 xuống 177,3 giây. [Trajectory X11 s0102](.harness-runs/local/inventory-v017-cont/jobs/public/d4.doi-chieu-nhap-kho.s0102__n8HSD7o/agent/trajectory.json)
- 0.17.0 ghi 21 `APITimeoutError` và một `InternalServerError` qua 16 task. Không ghi nhận lỗi `RateLimitError`. Từ mốc bắt đầu yêu cầu trong trajectory, cửa sổ trượt 60 giây có tối đa 11 yêu cầu và 136.999 token được gateway báo lại, gồm token cache. Pha agent dài nhất là 574,7 giây, ở task nhập kho `s0112` bị lỗi.

### Kết quả nhóm với 0.18.0

0.18.0 đạt **1 điểm local ở 8/16 task** trong cùng một job tuần tự, tối đa 32 yêu cầu mỗi task. Ba task kiểm kê tăng lên 1. Bảy task gặp `APITimeoutError` khiến trial dừng, gồm bốn task nhập kho. Nhập kho `s0125` cập nhật đúng ứng dụng nhưng đọc nhầm số hỏng và bỏ sót một mục giao thừa trong báo cáo. [Điểm local 0.18.0](.harness-runs/local/inventory-v018/score.json)

- Kiểm kê `s0100` lưu kế hoạch tính trong container. Agent dùng nó để ghi phiếu và lập JSON trong 23 yêu cầu, sau 324,4 giây. [Trajectory kiểm kê s0100](.harness-runs/local/inventory-v018/jobs/public/d1.dieu-chinh-ton-kho.s0100__VKvf3kv/agent/trajectory.json)
- Nhập kho `s0105` chuyển từ đọc ảnh sang khảo sát web rồi phải quay lại ảnh nhiều lần. Kiểm kê `s0101` tính xong kế hoạch nhưng hai lần gọi cuối bị timeout trước khi ghi. [Trajectory nhập kho s0105](.harness-runs/local/inventory-v018/jobs/public/d1.nhap-kho-theo-giao-hang.s0105__y4sYuUT/agent/trajectory.json) · [Trajectory kiểm kê s0101](.harness-runs/local/inventory-v018/jobs/public/d1.dieu-chinh-ton-kho.s0101__4BWAy2y/agent/trajectory.json)
- Trajectory ghi 26 `APITimeoutError` và 0 `RateLimitError`. Cửa sổ trượt 60 giây tính từ mốc bắt đầu yêu cầu có tối đa 8 yêu cầu và 121.083 token được gateway báo lại, gồm token cache. Pha agent dài nhất là 578,7 giây.

### Thử nghiệm trên tập con với 0.19.0

0.19.0 đạt **1 điểm local ở 2/7 task**. Năm task dừng với `APITimeoutError`. Trajectory ghi tổng cộng 19 timeout yêu cầu, một lỗi `InternalServerError` và không có 429. Pha agent dài nhất là 566,5 giây. Một số lượt đã trích được bảng từ ảnh nhưng vẫn quay lại ảnh khi nối với dữ liệu ứng dụng. Những lượt khác mới phát hiện thiếu thư viện hoặc lỗi trong script ở giai đoạn ghi kết quả. [Điểm local 0.19.0](.harness-runs/local/inventory-v019-trial/score.json)

### Đối chứng ba model với 0.21.0

Mỗi đối chứng dùng cùng mã agent, tối đa 32 yêu cầu mỗi task, hai task đồng thời và một model xuyên suốt. Ba task gồm kiểm kê từ PDF, nhập kho từ ảnh và điền form X11. Ô ghi thời gian pha agent tính bằng giây.

| Model | Kiểm kê `s0100` | Nhập kho `s0105` | X11 `s0100` | Yêu cầu / token trong cửa sổ 60 giây cao nhất | Timeout yêu cầu |
| --- | --- | --- | --- | ---: | ---: |
| V Flash | 0 · 556,0 | Lỗi · 556,4 | 0 · 321,6 | 10 / 78.802 | 2 |
| V Swift | 0 · 556,5 | 0 · 556,5 | 0 · 488,5 | 9 / 70.561 | 2 |
| V Pro | 0 · 554,9 | Lỗi · 554,9 | Lỗi · 554,5 | 7 / 50.221 | 6 |

Hai task web chờ hạn mức từ 251,1 đến 374,5 giây mỗi task. Không ghi nhận 429 trong ba lượt. Các cửa sổ token dùng usage gateway báo lại, gồm token cache. [V Flash](.harness-runs/local/inventory-v021-matrix-v-flash/score.json), [V Swift](.harness-runs/local/inventory-v021-matrix-v-swift/score.json), [V Pro](.harness-runs/local/inventory-v021-matrix-v-pro/score.json)

Trong lượt V Swift, task nhập kho đọc cùng tệp JavaScript tám lần trước khi thử ghi đầu ra. 0.22.0 đọc sớm các nguồn ghi rõ trong đề và trả số dòng chứa đường dẫn gọi web để agent mở đúng đoạn. 0.22.0 cũng thêm thước tọa độ cho ảnh X11 sau khi hai lượt đối chứng mất nhiều bước thử vị trí nút. [Trajectory nhập kho V Swift](.harness-runs/local/inventory-v021-matrix-v-swift/jobs/public/d1.nhap-kho-theo-giao-hang.s0105__7wRHiTx/agent/trajectory.json)

0.22.0 ưu tiên V Swift cho cập nhật web, V Pro cho X11 và các bước phân tích ảnh, triển khai hoặc đối soát khi phù hợp. V Flash có thể tiếp quản khi model ưu tiên hết hạn mức hoặc hết thời gian chờ. Lựa chọn ban đầu dựa thêm trên các lượt hỗn hợp 0.17.0–0.19.0. V Pro thực hiện phần lớn thao tác X11 trong các lượt đạt điểm. V Swift thực hiện các lượt ghi thành công ở nhiều task cập nhật giá trong 0.18.0. Ba đối chứng dùng một model đều chưa đạt điểm.

### Kết quả nhóm với 0.22.0

Lượt đủ 16 task chạy hai trial đồng thời và có **9/16 task đạt 1 điểm local**. Cả bốn task cập nhật giá đạt 1. Nhập kho `s0112` đạt 1 sau 274,5 giây. Hai lượt X11 chưa đạt điểm. [Điểm local 0.22.0](.harness-runs/local/inventory-v022-full/score.json)

Chạy lại riêng từng task với cùng checksum agent và tùy chọn cho kết quả **11/16 task đạt 1**. Kiểm kê `s0100` hoàn thành trong 244,3 giây. Nhập kho `s0105` hoàn thành trong 449,0 giây sau một timeout ở gateway và không phải chờ cấp hạn mức. Trong lượt tuần tự, mức cao nhất theo từng phút đồng hồ là 6 yêu cầu và 122.329 token. Lượt song song cao nhất là 11 yêu cầu và 152.092 token theo cùng cách đo. Không có 429 ở hai lượt. [Lượt tuần tự](.harness-runs/local/inventory-v022-isolated/score.json), [Điểm gộp cùng phiên bản](.harness-runs/local/inventory-v022-combined/score.json)

- Nhập kho `s0106` lập phiếu cho cả hai chứng từ hợp lệ nhưng thiếu các dòng giao thiếu của một chứng từ trong JSON. Lý do lưu khi đóng đơn cũng thiếu điều kiện phần còn lại sẽ không được giao.
- Nhập kho `s0111` thử đường dẫn chưa xác nhận, rồi kết luận đơn mua không hợp lệ sau khi đọc một phần danh sách. `s0125` ghi đúng trạng thái ứng dụng và thiếu một dòng chênh lệch trong JSON.
- Ở X11 `s0100`, Harbor Docker ném `RuntimeError` khi lệnh hết thời gian chờ sau 60 giây, làm trial dừng. `s0102` hết hai lượt gọi qua timeout và snapshot chưa có trường đáp án nào được lưu.

0.23.0 lập mục lục đường dẫn JavaScript xuyên suốt tệp, hỗ trợ đọc hết API phân trang và mở sớm PDF hoặc ảnh trong thư mục nguồn được nêu rõ. Khi nhận ra lệnh gửi thay đổi ứng dụng, harness ưu tiên kiểm trạng thái và ghi báo cáo ngay. Các lệnh container hết thời gian chờ được trả về như kết quả công cụ để agent có thể phục hồi. Thước tọa độ mặc định hiển thị trên ảnh toàn màn hình X11.

### Chẩn đoán trong lượt đầy đủ 0.23.0

Lượt chạy hai trial đồng thời kết thúc với **8/16 task đạt 1 điểm local**. Cả năm task nhập kho đạt 1. Hai task X11 vẫn chưa lưu đủ trường đã yêu cầu. [Điểm local 0.23.0](.harness-runs/local/inventory-v023-full/score.json)

- Nhập kho `s0105` đạt 1 trong 267,2 giây với 17 yêu cầu model. Harness mở sẵn ba ảnh và agent lưu bản chép ở yêu cầu đầu tiên. Lượt song song 0.22.0 của task này dùng 27 yêu cầu rồi timeout trước khi ghi báo cáo. [Trajectory 0.23.0](.harness-runs/local/inventory-v023-full/jobs/public/d1.nhap-kho-theo-giao-hang.s0105__NPZyDCB/agent/trajectory.json)
- Nhập kho `s0111` đạt 1 trong 107,6 giây với 7 yêu cầu. Lượt 0.22.0 đã kết luận nhầm đơn không hợp lệ sau khi gọi một đường dẫn phỏng đoán và đọc danh sách đơn mua chưa đủ trang.
- Kiểm kê `s0100` đạt 1 trong 148,0 giây. Agent dùng công cụ phân trang và tính bằng script. Kiểm kê `s0101` có JSON đúng, nhưng script lỗi sau lần gửi đầu tiên. Lượt ghi tiếp theo gửi lại cùng phiếu, dẫn đến tồn cuối sai. [Trajectory s0100](.harness-runs/local/inventory-v023-full/jobs/public/d1.dieu-chinh-ton-kho.s0100__Vi92UYD/agent/trajectory.json), [Trajectory s0101](.harness-runs/local/inventory-v023-full/jobs/public/d1.dieu-chinh-ton-kho.s0101__2PWyneD/agent/trajectory.json)
- Cập nhật giá `s0100` gửi sai cấu trúc form và thiếu JSON. Ở `s0101`, trạng thái giá cuối đúng nhưng nhật ký có một mã bị sửa ngoài phạm vi. Trong 0.24.0, hàm gửi form dùng trường ẩn của form thật. Nếu một script lỗi sau phản hồi HTTP 2xx, agent nhận thông tin về thao tác đã gửi và được nhắc đọc lại trạng thái trước khi thay đổi tiếp. Harness vẫn kiểm trạng thái ứng dụng khi đối soát đầu ra đã ghi.
- Cả bốn phiếu kiểm kê ở `s0106` bị gửi hai lần trong lượt 0.23.0. Bản 0.24.0 lưu phản hồi POST theo URL, phiên và nội dung gửi trong container của từng trial. Công cụ dùng lại phản hồi khi script gửi trùng. Kiểm thử với một máy chủ HTTP cục bộ xác nhận gửi cùng form hai lần chỉ tạo một thay đổi. Khi chưa có phản hồi kết luận, agent phải đọc lại trạng thái trước khi quyết định gửi lần nữa.
- Ở X11, agent mất nhiều lượt thử vị trí nút dù đã có thước. 0.24.0 bổ sung vị trí tâm được nhận dạng từ ảnh màn hình. Kiểm thử trên cùng ảnh môi trường Docker xác nhận nhận dạng được nhãn nút và trả về tọa độ pixel gốc.

### Chẩn đoán trong lượt đầy đủ 0.24.0

Lượt hai trial đồng thời kết thúc với **11/16 task đạt 1 điểm local**, cả hai task X11 đều đạt. Pha agent dài nhất là 541,3 giây. Trajectory ghi sáu timeout yêu cầu và không có 429. Theo mốc cấp hạn mức trên đồng hồ đơn điệu, cửa sổ 60 giây cao nhất có 11 yêu cầu và 153.118 token thực được báo lại. Hạn mức dành trước cao nhất trên cùng cửa sổ là 182.513 token. [Điểm local 0.24.0](.harness-runs/local/inventory-v024-full/score.json)

- Cập nhật giá `s0100` ghi và đọc lại đúng cả bốn mặt hàng trong 110,7 giây. Ở `s0101`, trạng thái ứng dụng đạt yêu cầu. Script đối soát phát hiện mã chép sai trong JSON và agent kết thúc trước khi sửa. [Trajectory s0100](.harness-runs/local/inventory-v024-full/jobs/public/d1.cap-nhat-gia-hang-loat.s0100__Cxtz9os/agent/trajectory.json), [trajectory s0101](.harness-runs/local/inventory-v024-full/jobs/public/d1.cap-nhat-gia-hang-loat.s0101__SgA66Nk/agent/trajectory.json)
- Kiểm kê `s0101` đọc trang đầu của bảng chứng từ qua bộ lọc ngày chưa có tác dụng. Ngày trên các dòng mẫu nằm ngoài khoảng yêu cầu. Agent sau đó lấy tồn hiện tại để tính bốn dòng cần khôi phục tồn tại mốc chốt, khiến phát sinh bốn phiếu sai. [Trajectory kiểm kê s0101](.harness-runs/local/inventory-v024-full/jobs/public/d1.dieu-chinh-ton-kho.s0101__nBo938J/agent/trajectory.json)
- Kiểm kê `s0105` ghi được JSON. Script nhận HTTP 200 khi gửi form, rồi kiểm tra JSON và kết thúc mà chưa đọc lại bản ghi ứng dụng. Snapshot xác nhận chưa có phiếu nào được lưu. [Trajectory kiểm kê s0105](.harness-runs/local/inventory-v024-full/jobs/public/d1.dieu-chinh-ton-kho.s0105__krPMsEG/agent/trajectory.json)
- Task X11 `s0100` đạt 1 trong 87,2 giây với 12 yêu cầu model. Lượt trước dùng 31 yêu cầu, bấm thử nhiều vị trí và thiếu cả ba trường đã lưu. Với tọa độ OCR, agent bấm đúng nút chuyển trang trong yêu cầu đầu tiên rồi lưu form. [Trajectory X11 s0100](.harness-runs/local/inventory-v024-full/jobs/public/d4.doi-chieu-nhap-kho.s0100__xPfNhFK/agent/trajectory.json)
- Task X11 `s0102` đạt 1 trong 112,4 giây với 15 yêu cầu. Bản 0.23.0 bị lỗi ở task này sau nhiều lượt dò tọa độ.
- Nhập kho `s0112` đạt 1 với hai timeout yêu cầu. Trajectory ghi một lần dùng lại phản hồi của POST trùng trong lượt. [Trajectory nhập kho s0112](.harness-runs/local/inventory-v024-full/jobs/public/d1.nhap-kho-theo-giao-hang.s0112__7mjkDsE/agent/trajectory.json)

Lượt xác minh tuần tự cùng checksum mã nguồn khôi phục điểm cập nhật giá `s0101` trong 311,6 giây, kiểm kê `s0101` trong 326,4 giây và kiểm kê `s0105` trong 97,3 giây. Kiểm kê `s0101` đọc ngày chứng từ theo định dạng `dd.mm.yyyy` và giữ đúng phạm vi biến động sau ngày chốt. Kiểm kê `s0105` đọc lại form và gửi được các dòng điều chỉnh. [Lượt cập nhật giá](.harness-runs/local/inventory-v024-isolated-price/score.json), [lượt kiểm kê](.harness-runs/local/inventory-v024-isolated-stock/score.json)

Nhập kho `s0105` đạt 1 trong 261,2 giây khi chạy riêng. `s0106` đã ghi các phiếu đúng số lượng nhận sau khi áp dụng giới hạn, nhưng báo cáo thiếu một dòng giao thừa và lý do đóng đơn thiếu xác nhận phần còn lại sẽ không giao. Điểm gộp ở mốc này là **15/16**. [Lượt nhập kho tuần tự](.harness-runs/local/inventory-v024-isolated-receiving/score.json), [Điểm gộp 0.24.0](.harness-runs/local/inventory-v024-combined/score.json)

### Xác nhận 16/16 trên 0.24.0

Lượt chạy lại cuối của nhập kho `s0106` đạt 1 trong 78,0 giây, với 8 yêu cầu model. Báo cáo có đủ chín dòng chênh lệch và lý do đóng đơn ghi đủ căn cứ. Lượt này khép lại kết quả **16/16 task đạt 1 điểm local theo ground truth**. Báo cáo cuối gồm 11 kết quả từ lượt chạy cả nhóm với `-n 2` và 5 kết quả từ các lượt chạy lại riêng với `-n 1`. Năm job có cùng SHA-256 mã agent `8518373ca81e302e93d44afba3b56d169cc0efd30ad4ac9b4852b0dd9575494b`, cùng model cấu hình qua gateway và cùng `max_turns=32`. Giá trị băm của ground truth và bộ quy tắc khớp baseline 0.16.0. [Lượt chạy lại cuối](.harness-runs/local/inventory-v024-isolated-receiving-retry/score.json), [báo cáo cuối 16/16](.harness-runs/local/inventory-v024-final/score.json)

| Task | Baseline 0.16.0 | Bản 0.24.0 | Pha agent đạt điểm (giây) |
| --- | ---: | ---: | ---: |
| `d1.cap-nhat-gia-hang-loat.s0100` | 0 | 1 | 110,7 |
| `d1.cap-nhat-gia-hang-loat.s0101` | 0 | 1 | 311,6 |
| `d1.cap-nhat-gia-hang-loat.s0103` | 0 | 1 | 122,5 |
| `d1.cap-nhat-gia-hang-loat.s0117` | 1 | 1 | 378,9 |
| `d1.nhap-kho-theo-giao-hang.s0105` | Lỗi timeout | 1 | 261,2 |
| `d1.nhap-kho-theo-giao-hang.s0106` | 0 | 1 | 78,0 |
| `d1.nhap-kho-theo-giao-hang.s0111` | 0 | 1 | 137,1 |
| `d1.nhap-kho-theo-giao-hang.s0112` | 0 | 1 | 427,2 |
| `d1.nhap-kho-theo-giao-hang.s0125` | 1 | 1 | 228,5 |
| `d1.dieu-chinh-ton-kho.s0100` | 0 | 1 | 280,2 |
| `d1.dieu-chinh-ton-kho.s0101` | 0 | 1 | 326,4 |
| `d1.dieu-chinh-ton-kho.s0103` | 0 | 1 | 302,7 |
| `d1.dieu-chinh-ton-kho.s0105` | 0 | 1 | 97,3 |
| `d1.dieu-chinh-ton-kho.s0106` | 0 | 1 | 475,0 |
| `d4.doi-chieu-nhap-kho.s0100` | 1 | 1 | 87,2 |
| `d4.doi-chieu-nhap-kho.s0102` | 0 | 1 | 112,4 |

Trong các job tuần tự 0.24.0, cửa sổ 60 giây theo mốc cấp hạn mức có tối đa 11 yêu cầu và 146.953 token được gateway báo lại. Hạn mức dành trước cao nhất là 161.984 token. Có hai timeout ở cấp yêu cầu và cả hai trial vẫn đạt 1. Không có lỗi 429 trong các job của kết quả cuối. Pha agent thành công dài nhất là 475,0 giây trong lượt song song và 326,4 giây trong các lượt chạy riêng.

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
