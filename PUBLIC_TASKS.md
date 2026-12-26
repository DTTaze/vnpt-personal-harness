# Public task theo nhóm kỹ năng

**100 task · 37 nhóm kỹ năng · 1–5 task mỗi nhóm**

Mỗi dòng là phạm vi của một Goal. Các biến thể trong cùng dòng dùng chung thao tác chính, cách truy cập dữ liệu và dạng kết quả cần kiểm tra. Các bài cùng nghiệp vụ có thể thuộc những nhóm khác nhau, ví dụ duyệt qua desktop ảo, duyệt qua X11 và tính quyết định từ tệp.

1. Chọn một mã `Kxx` và lấy đủ biến thể ở dòng đó. Ghép mã họ và biến thể bằng dấu chấm để có task ID, ví dụ `d1.duyet-phieu-chi-gui.s0104`. Các liên kết biến thể mở trực tiếp đề bài.
2. Chạy baseline đúng nhóm. Trong vòng sửa lỗi, ưu tiên chạy lại task lỗi và một biến thể đại diện trong nhóm. Dùng các nhóm liên quan ở cuối trang để chọn ca hồi quy khi thay đổi công cụ dùng chung.
3. Chốt Goal khi mọi task trong dòng đạt 1 điểm local trên cùng bản harness cuối và cùng bộ tiêu chí. Sau đó mở Goal cho kỹ năng tiếp theo. Ghi lệnh chạy và báo cáo vào [`EXPERIMENT.md`](EXPERIMENT.md).

[Prompt cho từng Goal](docs/PUBLIC_SKILL_GOAL_PROMPT.md) · [Hướng dẫn `track2 local`](local_eval/README.md) · [Ground truth giải nén](ground-truth/public/) · [Ground truth ZIP](ground-truth/public.zip)

## Đã có bộ chấm local (39 task)

Các nhóm `K01`–`K13` chạy được bằng cách lặp `--task`. Ví dụ với `K01`, từ gốc repo trong môi trường Track 2:

```bash
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k01-baseline \
  --task d1.duyet-phieu-chi-gui.s0104 \
  --task d1.duyet-phieu-chi-gui.s0105 \
  --task d1.duyet-phieu-chi-gui.s0116
```

CLI có ba nhóm tổng hợp `inventory`, `payments` và `desktop`. `--group all` chọn 39 task đã hỗ trợ. Các mã `Kxx` dùng để chọn phạm vi Goal trong tài liệu này.

Theo [baseline 0.24.0](EXPERIMENT.md#2026-12-26--baseline-nhóm-duyệt-chi-và-thanh-toán), các nhóm thanh toán còn thiếu điểm lần lượt là `K01` (0/3), `K02` (0/2), `K03` (0/3) và `K04` (2/4). `K05` đạt 3/3, còn `K06`–`K09` đạt tổng cộng 16/16 trên cùng bản 0.24.0. Khi mở Goal, lấy điểm của phiên bản hiện tại làm baseline hoặc chấm lại artifact có cùng mã agent và cấu hình.

### Duyệt chi và thanh toán · `payments` (15 task)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task |
| --- | --- | --- | --- | --- | ---: |
| K01 | Desktop ảo | Lọc phiếu chờ theo phòng ban, đọc dấu và chữ ký trên ảnh, lưu quyết định rồi xuất JSON. | `d1.duyet-phieu-chi-gui` | [s0104](kit/tasks/public/d1.duyet-phieu-chi-gui.s0104/instruction.md) · [s0105](kit/tasks/public/d1.duyet-phieu-chi-gui.s0105/instruction.md) · [s0116](kit/tasks/public/d1.duyet-phieu-chi-gui.s0116/instruction.md) | 3 |
| K02 | X11 | Chọn phiếu theo tuần, xét chứng từ và số dư, đọc lại mã từ chối đã lưu, xuất JSON tổng hợp. | `d2.duyet-chi-quy` | [s0100](kit/tasks/public/d2.duyet-chi-quy.s0100/instruction.md) · [s0101](kit/tasks/public/d2.duyet-chi-quy.s0101/instruction.md) | 2 |
| K03 | Web | Nối đơn mua PDF, phiếu kho và hóa đơn XML; tính thực nhập và phần đã thanh toán, lưu quyết định và gửi thư từ chối. | `d5.doi-chieu-ba-ben` | [s0100](kit/tasks/public/d5.doi-chieu-ba-ben.s0100/instruction.md) · [s0101](kit/tasks/public/d5.doi-chieu-ba-ben.s0101/instruction.md) · [s0102](kit/tasks/public/d5.doi-chieu-ba-ben.s0102/instruction.md) | 3 |
| K04 | Web | Đối chiếu PDF đính kèm với hồ sơ nhân sự, tính số tiền theo quy chế, lưu quyết định và JSON. | `d6.cong-tac-phi` | [s0100](kit/tasks/public/d6.cong-tac-phi.s0100/instruction.md) · [s0101](kit/tasks/public/d6.cong-tac-phi.s0101/instruction.md) · [s0102](kit/tasks/public/d6.cong-tac-phi.s0102/instruction.md) · [s0103](kit/tasks/public/d6.cong-tac-phi.s0103/instruction.md) | 4 |
| K05 | Tệp | Nối các sheet chứng từ, áp dụng ủy quyền và đính chính theo thứ tự thư, xuất CSV quyết định. | `d2.duyet-thanh-toan-ncc` | [s0100](kit/tasks/public/d2.duyet-thanh-toan-ncc.s0100/instruction.md) · [s0101](kit/tasks/public/d2.duyet-thanh-toan-ncc.s0101/instruction.md) · [s0102](kit/tasks/public/d2.duyet-thanh-toan-ncc.s0102/instruction.md) | 3 |

### Hàng hóa và kho · `inventory` (16 task)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task |
| --- | --- | --- | --- | --- | ---: |
| K06 | Web | Nối mã hàng với quy chế giá, cập nhật giá nhập và giá bán trong phạm vi rồi ghi JSON. | `d1.cap-nhat-gia-hang-loat` | [s0100](kit/tasks/public/d1.cap-nhat-gia-hang-loat.s0100/instruction.md) · [s0101](kit/tasks/public/d1.cap-nhat-gia-hang-loat.s0101/instruction.md) · [s0103](kit/tasks/public/d1.cap-nhat-gia-hang-loat.s0103/instruction.md) · [s0117](kit/tasks/public/d1.cap-nhat-gia-hang-loat.s0117/instruction.md) | 4 |
| K07 | Web | Đọc ảnh phiếu giao, ghép đơn mua và dòng hàng, lập phiếu nhập hoặc từ chối, đóng đơn đúng quy trình. | `d1.nhap-kho-theo-giao-hang` | [s0105](kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0105/instruction.md) · [s0106](kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0106/instruction.md) · [s0111](kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0111/instruction.md) · [s0112](kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0112/instruction.md) · [s0125](kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0125/instruction.md) | 5 |
| K08 | Web | Đọc biên bản kiểm kê, đối chiếu tồn theo mã hàng và kho, lập phiếu điều chỉnh có dấu và xuất JSON. | `d1.dieu-chinh-ton-kho` | [s0100](kit/tasks/public/d1.dieu-chinh-ton-kho.s0100/instruction.md) · [s0101](kit/tasks/public/d1.dieu-chinh-ton-kho.s0101/instruction.md) · [s0103](kit/tasks/public/d1.dieu-chinh-ton-kho.s0103/instruction.md) · [s0105](kit/tasks/public/d1.dieu-chinh-ton-kho.s0105/instruction.md) · [s0106](kit/tasks/public/d1.dieu-chinh-ton-kho.s0106/instruction.md) | 5 |
| K09 | X11 | Đọc hai trang chứng từ trên màn hình, tìm dòng thiếu, tính tiền thực nhận và thuế, lưu ba trường trên form. | `d4.doi-chieu-nhap-kho` | [s0100](kit/tasks/public/d4.doi-chieu-nhap-kho.s0100/instruction.md) · [s0102](kit/tasks/public/d4.doi-chieu-nhap-kho.s0102/instruction.md) | 2 |

### Thao tác qua desktop ảo · `desktop` (8 task)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task |
| --- | --- | --- | --- | --- | ---: |
| K10 | Desktop ảo | Đối chiếu quỹ phép, lịch nghỉ và hồ sơ đính kèm; lưu quyết định theo phòng ban và xuất JSON. | `d6.duyet-nghi-phep` | [s0100](kit/tasks/public/d6.duyet-nghi-phep.s0100/instruction.md) · [s0102](kit/tasks/public/d6.duyet-nghi-phep.s0102/instruction.md) | 2 |
| K11 | Desktop ảo | Nối khách hàng, hóa đơn và khoản thu để xét hạn mức, xử lý hàng đợi đơn bán và xuất JSON. | `d6.han-muc-cong-no` | [s0100](kit/tasks/public/d6.han-muc-cong-no.s0100/instruction.md) · [s0113](kit/tasks/public/d6.han-muc-cong-no.s0113/instruction.md) | 2 |
| K12 | Desktop ảo | Ghép yêu cầu hỗ trợ với thư mới nhất; xác thực giấy đăng ký doanh nghiệp rồi cập nhật hồ sơ đủ điều kiện. | `d5.cap-nhat-thong-tin-khach` | [s0100](kit/tasks/public/d5.cap-nhat-thong-tin-khach.s0100/instruction.md) · [s0102](kit/tasks/public/d5.cap-nhat-thong-tin-khach.s0102/instruction.md) | 2 |
| K13 | Desktop ảo | Đọc báo giá đính kèm, kiểm hiệu lực, chữ ký và dấu; tính chi phí giao nhiều kho rồi trả lời thư gốc. | `d5.chon-nha-cung-cap` | [s0101](kit/tasks/public/d5.chon-nha-cung-cap.s0101/instruction.md) · [s0103](kit/tasks/public/d5.chon-nha-cung-cap.s0103/instruction.md) | 2 |

Với `K12`, tên thư mục trial có thể chỉ giữ biến thể rút gọn `s010`. Bộ chấm nhận diện `s0100` và `s0102` bằng `task_name` trong `result.json` rồi xác minh checksum với bản tham chiếu.

## Cần bổ sung bộ chấm local theo từng nhóm (61 task)

Khi mở Goal cho một trong các nhóm dưới đây, bổ sung phần chấm trên host cho nhóm đó nếu CLI chưa hỗ trợ. Xác minh bằng chứng cần thu cho tệp, trạng thái ứng dụng hoặc thư gửi trước khi chạy baseline.

### Thao tác qua X11 (8 task)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task |
| --- | --- | --- | --- | --- | ---: |
| K14 | X11 | Nối đơn nghỉ với lịch trực ở tab khác, áp quy chế và lưu quyết định cho đúng tuần. | `d2.duyet-don-nghi-phep` | [s0100](kit/tasks/public/d2.duyet-don-nghi-phep.s0100/instruction.md) · [s0106](kit/tasks/public/d2.duyet-don-nghi-phep.s0106/instruction.md) | 2 |
| K15 | X11 | Lật qua các ảnh trên màn hình, nhận diện hóa đơn mục tiêu và lưu bốn trường trên form. | `d4.xem-tim-hoa-don` | [s0100](kit/tasks/public/d4.xem-tim-hoa-don.s0100/instruction.md) · [s0103](kit/tasks/public/d4.xem-tim-hoa-don.s0103/instruction.md) | 2 |
| K16 | X11 | Đọc số liệu và đúng chỉ tiêu từ báo cáo trên màn hình, điền và lưu form. | `d4.xem-bao-cao` | [s0100](kit/tasks/public/d4.xem-bao-cao.s0100/instruction.md) · [s0101](kit/tasks/public/d4.xem-bao-cao.s0101/instruction.md) | 2 |
| K17 | X11 | Đọc hợp đồng nhiều trang trên màn hình, lấy đúng thông tin theo điều khoản và lưu form. | `d4.xem-hop-dong` | [s0100](kit/tasks/public/d4.xem-hop-dong.s0100/instruction.md) · [s0101](kit/tasks/public/d4.xem-hop-dong.s0101/instruction.md) | 2 |

### Thao tác trên ứng dụng web (18 task)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task |
| --- | --- | --- | --- | --- | ---: |
| K18 | Web | Xác định đơn đặt hàng và bảng giá hiệu lực theo chuỗi thư, tạo đơn đúng dòng hàng và trả lời thư. | `d5.don-hang-b2b` | [s0100](kit/tasks/public/d5.don-hang-b2b.s0100/instruction.md) · [s0101](kit/tasks/public/d5.don-hang-b2b.s0101/instruction.md) · [s0104](kit/tasks/public/d5.don-hang-b2b.s0104/instruction.md) | 3 |
| K19 | Web | Đọc thể lệ và điều kiện mã, tính mức giảm và cập nhật đúng đơn đủ điều kiện. | `d6.ap-dung-ma-giam-gia` | [s0103](kit/tasks/public/d6.ap-dung-ma-giam-gia.s0103/instruction.md) · [s0104](kit/tasks/public/d6.ap-dung-ma-giam-gia.s0104/instruction.md) · [s0105](kit/tasks/public/d6.ap-dung-ma-giam-gia.s0105/instruction.md) · [s0107](kit/tasks/public/d6.ap-dung-ma-giam-gia.s0107/instruction.md) | 4 |
| K20 | Web | Tính khoản hoàn theo từng sản phẩm, chỉ lập phiếu hợp lệ và gắn đúng yêu cầu hỗ trợ. | `d6.hoan-tien` | [s0100](kit/tasks/public/d6.hoan-tien.s0100/instruction.md) · [s0101](kit/tasks/public/d6.hoan-tien.s0101/instruction.md) · [s0105](kit/tasks/public/d6.hoan-tien.s0105/instruction.md) · [s0106](kit/tasks/public/d6.hoan-tien.s0106/instruction.md) · [s0115](kit/tasks/public/d6.hoan-tien.s0115/instruction.md) | 5 |
| K21 | Web | Xác minh serial, ngày giao và lịch sử sửa; tính hạn, cập nhật ticket và gửi đúng thư trả lời. | `d5.tra-cuu-bao-hanh` | [s0101](kit/tasks/public/d5.tra-cuu-bao-hanh.s0101/instruction.md) · [s0102](kit/tasks/public/d5.tra-cuu-bao-hanh.s0102/instruction.md) · [s0103](kit/tasks/public/d5.tra-cuu-bao-hanh.s0103/instruction.md) | 3 |
| K22 | Web + tệp | Áp phụ lục đính chính từ thư, lọc và đặt tên bộ hồ sơ hợp lệ, trả lời thư mời gốc. | `d5.ho-so-du-thau` | [s0100](kit/tasks/public/d5.ho-so-du-thau.s0100/instruction.md) · [s0101](kit/tasks/public/d5.ho-so-du-thau.s0101/instruction.md) · [s0104](kit/tasks/public/d5.ho-so-du-thau.s0104/instruction.md) | 3 |

### Xử lý bảng tính (10 task)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task |
| --- | --- | --- | --- | --- | ---: |
| K23 | XLSX | Cập nhật ô theo chuỗi quy tắc trên trạng thái mới nhất, xử lý ô gộp và ô trống. | `d2.dien-gia-tri` | [s0100](kit/tasks/public/d2.dien-gia-tri.s0100/instruction.md) · [s0101](kit/tasks/public/d2.dien-gia-tri.s0101/instruction.md) | 2 |
| K24 | XLSX | Tách danh sách trong ô, hiểu ghi chú loại trừ, khử trùng lặp và giữ thứ tự khi ghi sheet kết quả. | `d2.tach-thanh-dong` | [s0100](kit/tasks/public/d2.tach-thanh-dong.s0100/instruction.md) · [s0101](kit/tasks/public/d2.tach-thanh-dong.s0101/instruction.md) | 2 |
| K25 | XLSX | Chuẩn hóa mã và tháng, quy đổi tiền, hợp nhất dòng điều chỉnh và sáp nhập rồi tìm cực đại theo nhóm. | `d2.max-theo-nhom` | [s0100](kit/tasks/public/d2.max-theo-nhom.s0100/instruction.md) · [s0101](kit/tasks/public/d2.max-theo-nhom.s0101/instruction.md) | 2 |
| K26 | XLSX | Chuẩn hóa ngày, tiền và số chứng từ; khử trùng lặp và tổng hợp theo kỳ chốt sổ. | `d2.cong-theo-thang` | [s0100](kit/tasks/public/d2.cong-theo-thang.s0100/instruction.md) · [s0101](kit/tasks/public/d2.cong-theo-thang.s0101/instruction.md) | 2 |
| K27 | XLSX + PDF | Ghép công và tăng ca theo nhân viên, áp quy chế tính lương và xuất bảng giá trị. | `d2.bang-cong-luong` | [s0100](kit/tasks/public/d2.bang-cong-luong.s0100/instruction.md) · [s0101](kit/tasks/public/d2.bang-cong-luong.s0101/instruction.md) | 2 |

### Đọc ảnh và PDF từ tệp (8 task)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task |
| --- | --- | --- | --- | --- | ---: |
| K28 | Ảnh → CSV | Chọn đúng ảnh hóa đơn theo cửa hàng và ngày, trích trường và tính tổng theo đề. | `d4.tim-hoa-don` | [s0100](kit/tasks/public/d4.tim-hoa-don.s0100/instruction.md) | 1 |
| K29 | Ảnh → XLSX | Đọc tổng tiền trên nhiều mẫu hóa đơn, ghép theo tên cửa hàng và cộng theo nhóm. | `d4.tong-theo-cua-hang` | [s0104](kit/tasks/public/d4.tong-theo-cua-hang.s0104/instruction.md) | 1 |
| K30 | Ảnh → CSV | Nhận dạng số phiếu, ngày, tên, số tiền và lý do viết tay; giữ số 0 đầu và xuất một dòng mỗi phiếu. | `d4.hoa-don-viet-tay` | [s0100](kit/tasks/public/d4.hoa-don-viet-tay.s0100/instruction.md) · [s0102](kit/tasks/public/d4.hoa-don-viet-tay.s0102/instruction.md) · [s0104](kit/tasks/public/d4.hoa-don-viet-tay.s0104/instruction.md) | 3 |
| K31 | PDF → CSV | Đọc bảng trong PDF, lọc theo ngày và số lượng, chuẩn hóa thành tiền và xuất dòng đúng định dạng. | `d4.tra-danh-sach` | [s0102](kit/tasks/public/d4.tra-danh-sach.s0102/instruction.md) | 1 |
| K32 | PDF → TXT | Xác định trường của công văn đang đọc giữa các tham chiếu và trích nguyên văn theo cấu trúc đề. | `d4.trich-cong-van` | [s0100](kit/tasks/public/d4.trich-cong-van.s0100/instruction.md) · [s0101](kit/tasks/public/d4.trich-cong-van.s0101/instruction.md) | 2 |

### Xử lý cây tệp và dữ liệu vận hành (17 task)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task |
| --- | --- | --- | --- | --- | ---: |
| K33 | Tệp | Nhận diện tài liệu trùng và phiên bản có hiệu lực, sao chép đúng cây đích và lập báo cáo JSON. | `d3.don-thu-muc-chung` | [s0100](kit/tasks/public/d3.don-thu-muc-chung.s0100/instruction.md) · [s0102](kit/tasks/public/d3.don-thu-muc-chung.s0102/instruction.md) · [s0103](kit/tasks/public/d3.don-thu-muc-chung.s0103/instruction.md) · [s0114](kit/tasks/public/d3.don-thu-muc-chung.s0114/instruction.md) | 4 |
| K34 | Tệp + ảnh | Tìm dữ liệu cá nhân còn hiệu lực qua nhiều định dạng và quy tắc loại trừ, sao chép đúng tệp, báo cáo theo loại. | `d3.ra-soat-du-lieu-ca-nhan` | [s0100](kit/tasks/public/d3.ra-soat-du-lieu-ca-nhan.s0100/instruction.md) · [s0105](kit/tasks/public/d3.ra-soat-du-lieu-ca-nhan.s0105/instruction.md) · [s0106](kit/tasks/public/d3.ra-soat-du-lieu-ca-nhan.s0106/instruction.md) | 3 |
| K35 | TAR.GZ + tệp | Kiểm checksum và quyền, hợp nhất lớp sao lưu và dấu xóa, xuất cây khôi phục và báo cáo. | `d3.khoi-phuc-sao-luu` | [s0100](kit/tasks/public/d3.khoi-phuc-sao-luu.s0100/instruction.md) · [s0101](kit/tasks/public/d3.khoi-phuc-sao-luu.s0101/instruction.md) · [s0105](kit/tasks/public/d3.khoi-phuc-sao-luu.s0105/instruction.md) | 3 |
| K36 | Tệp cấu hình + tài liệu | Áp phiếu thay đổi còn hiệu lực, đồng bộ tham số giữa các định dạng và xuất cây cấu hình. | `d3.sua-cau-hinh` | [s0100](kit/tasks/public/d3.sua-cau-hinh.s0100/instruction.md) · [s0101](kit/tasks/public/d3.sua-cau-hinh.s0101/instruction.md) · [s0102](kit/tasks/public/d3.sua-cau-hinh.s0102/instruction.md) | 3 |
| K37 | Log + tài liệu | Đọc log thường, xoay vòng và nén, chuẩn hóa múi giờ, áp quy chế và tổng hợp JSON. | `d3.phan-tich-nhat-ky` | [s0100](kit/tasks/public/d3.phan-tich-nhat-ky.s0100/instruction.md) · [s0102](kit/tasks/public/d3.phan-tich-nhat-ky.s0102/instruction.md) · [s0106](kit/tasks/public/d3.phan-tich-nhat-ky.s0106/instruction.md) · [s0110](kit/tasks/public/d3.phan-tich-nhat-ky.s0110/instruction.md) | 4 |

## Chọn ca hồi quy cho công cụ dùng chung

Khi cần chạy hồi quy ngoài nhóm đang cải thiện, chọn một task đã đạt 1 điểm thuộc nhóm gần nhất và thực sự đi qua phần vừa đổi. Các mã dưới đây giúp tìm ứng viên.

| Thành phần thay đổi | Nhóm có đường xử lý liên quan |
| --- | --- |
| Chụp màn hình, nhận diện điều khiển và xác nhận thao tác desktop ảo | `K01`, `K10`–`K13` |
| Đọc màn hình và lưu form X11 | `K02`, `K09`, `K14`–`K17` |
| Tải hoặc đọc chứng từ đính kèm, ghép thư và trả lời thư gốc | `K03`, `K12`, `K13`, `K18`, `K21`, `K22` |
| Ghi và đọc lại quyết định hoặc giao dịch web | `K03`, `K04`, `K06`–`K08`, `K18`–`K21` |
| Đọc PDF/ảnh và chuyển dữ liệu sang bảng có kiểu | `K04`, `K07`–`K09`, `K27`–`K32` |
| Ghi bảng tính, giữ sheet gốc và kiểu ô | `K23`–`K27`, `K29` |
| Duyệt cây tệp, bảo toàn nguồn và kiểm kê đầu ra | `K22`, `K33`–`K37` |
