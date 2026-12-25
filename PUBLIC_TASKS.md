# Phân nhóm task public

**100 task · 37 họ đề · 9 nhóm nghiệp vụ**

**Ground truth của tập public** nằm trong [bản giải nén `ground-truth/public/`](./ground-truth/public/) và [tệp ZIP `ground-truth/public.zip`](./ground-truth/public.zip).

Mỗi dòng gom các biến thể của cùng một họ đề. Ghép mã họ và biến thể bằng dấu chấm để có mã đầy đủ, ví dụ `d1.cap-nhat-gia-hang-loat.s0100`. Bấm vào mã biến thể để mở đề bài.

Ba mối liên hệ đáng chú ý khi đọc đề

- **Tìm hóa đơn và duyệt nghỉ phép** đều có hai cách thao tác cho cùng một nghiệp vụ. Xem nhóm 7 và nhóm 3 để so sánh giao diện.
- **Nhập kho và thanh toán** cùng cần đối chiếu chứng từ. Có thể đọc nhóm 1 cùng bài đối chiếu ba bên ở nhóm 2.
- **Xử lý thư** xuất hiện trong đơn hàng B2B ở nhóm 4 và các bài chọn nhà cung cấp, xử lý hồ sơ dự thầu ở nhóm 5.

## 1. Hàng hóa và kho (16 task)

| Công việc | Môi trường chính | Mã họ | Biến thể |
|---|---|---|---|
| Cập nhật giá hàng loạt | Web | `d1.cap-nhat-gia-hang-loat` | [s0100](kit/tasks/public/d1.cap-nhat-gia-hang-loat.s0100/instruction.md) · [s0101](kit/tasks/public/d1.cap-nhat-gia-hang-loat.s0101/instruction.md) · [s0103](kit/tasks/public/d1.cap-nhat-gia-hang-loat.s0103/instruction.md) · [s0117](kit/tasks/public/d1.cap-nhat-gia-hang-loat.s0117/instruction.md) |
| Nhập kho theo phiếu giao hàng | Web | `d1.nhap-kho-theo-giao-hang` | [s0105](kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0105/instruction.md) · [s0106](kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0106/instruction.md) · [s0111](kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0111/instruction.md) · [s0112](kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0112/instruction.md) · [s0125](kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0125/instruction.md) |
| Điều chỉnh tồn kho sau kiểm kê | Web | `d1.dieu-chinh-ton-kho` | [s0100](kit/tasks/public/d1.dieu-chinh-ton-kho.s0100/instruction.md) · [s0101](kit/tasks/public/d1.dieu-chinh-ton-kho.s0101/instruction.md) · [s0103](kit/tasks/public/d1.dieu-chinh-ton-kho.s0103/instruction.md) · [s0105](kit/tasks/public/d1.dieu-chinh-ton-kho.s0105/instruction.md) · [s0106](kit/tasks/public/d1.dieu-chinh-ton-kho.s0106/instruction.md) |
| Đối chiếu hóa đơn với biên bản kiểm nhận | Ứng dụng X11 | `d4.doi-chieu-nhap-kho` | [s0100](kit/tasks/public/d4.doi-chieu-nhap-kho.s0100/instruction.md) · [s0102](kit/tasks/public/d4.doi-chieu-nhap-kho.s0102/instruction.md) |

## 2. Duyệt chi và thanh toán (15 task)

| Công việc | Môi trường chính | Mã họ | Biến thể |
|---|---|---|---|
| Duyệt phiếu chi theo phòng ban | Desktop ảo | `d1.duyet-phieu-chi-gui` | [s0104](kit/tasks/public/d1.duyet-phieu-chi-gui.s0104/instruction.md) · [s0105](kit/tasks/public/d1.duyet-phieu-chi-gui.s0105/instruction.md) · [s0116](kit/tasks/public/d1.duyet-phieu-chi-gui.s0116/instruction.md) |
| Duyệt chi quỹ theo tuần | Ứng dụng X11 | `d2.duyet-chi-quy` | [s0100](kit/tasks/public/d2.duyet-chi-quy.s0100/instruction.md) · [s0101](kit/tasks/public/d2.duyet-chi-quy.s0101/instruction.md) |
| Xét thanh toán cho nhà cung cấp | Tệp | `d2.duyet-thanh-toan-ncc` | [s0100](kit/tasks/public/d2.duyet-thanh-toan-ncc.s0100/instruction.md) · [s0101](kit/tasks/public/d2.duyet-thanh-toan-ncc.s0101/instruction.md) · [s0102](kit/tasks/public/d2.duyet-thanh-toan-ncc.s0102/instruction.md) |
| Đối chiếu ba bên trước khi duyệt chi | Web | `d5.doi-chieu-ba-ben` | [s0100](kit/tasks/public/d5.doi-chieu-ba-ben.s0100/instruction.md) · [s0101](kit/tasks/public/d5.doi-chieu-ba-ben.s0101/instruction.md) · [s0102](kit/tasks/public/d5.doi-chieu-ba-ben.s0102/instruction.md) |
| Xét thanh toán công tác phí | Web | `d6.cong-tac-phi` | [s0100](kit/tasks/public/d6.cong-tac-phi.s0100/instruction.md) · [s0101](kit/tasks/public/d6.cong-tac-phi.s0101/instruction.md) · [s0102](kit/tasks/public/d6.cong-tac-phi.s0102/instruction.md) · [s0103](kit/tasks/public/d6.cong-tac-phi.s0103/instruction.md) |

## 3. Nhân sự và tiền lương (6 task)

| Công việc | Môi trường chính | Mã họ | Biến thể |
|---|---|---|---|
| Duyệt đơn nghỉ theo tuần | Ứng dụng X11 | `d2.duyet-don-nghi-phep` | [s0100](kit/tasks/public/d2.duyet-don-nghi-phep.s0100/instruction.md) · [s0106](kit/tasks/public/d2.duyet-don-nghi-phep.s0106/instruction.md) |
| Duyệt đơn nghỉ đang chờ xử lý | Desktop ảo | `d6.duyet-nghi-phep` | [s0100](kit/tasks/public/d6.duyet-nghi-phep.s0100/instruction.md) · [s0102](kit/tasks/public/d6.duyet-nghi-phep.s0102/instruction.md) |
| Tính lương từ chấm công và làm thêm giờ | Tệp | `d2.bang-cong-luong` | [s0100](kit/tasks/public/d2.bang-cong-luong.s0100/instruction.md) · [s0101](kit/tasks/public/d2.bang-cong-luong.s0101/instruction.md) |

## 4. Bán hàng và chăm sóc khách hàng (19 task)

| Công việc | Môi trường chính | Mã họ | Biến thể |
|---|---|---|---|
| Xử lý đơn hàng B2B qua thư | Web | `d5.don-hang-b2b` | [s0100](kit/tasks/public/d5.don-hang-b2b.s0100/instruction.md) · [s0101](kit/tasks/public/d5.don-hang-b2b.s0101/instruction.md) · [s0104](kit/tasks/public/d5.don-hang-b2b.s0104/instruction.md) |
| Kiểm tra hạn mức công nợ | Desktop ảo | `d6.han-muc-cong-no` | [s0100](kit/tasks/public/d6.han-muc-cong-no.s0100/instruction.md) · [s0113](kit/tasks/public/d6.han-muc-cong-no.s0113/instruction.md) |
| Cập nhật thông tin khách hàng | Desktop ảo | `d5.cap-nhat-thong-tin-khach` | [s0100](kit/tasks/public/d5.cap-nhat-thong-tin-khach.s0100/instruction.md) · [s0102](kit/tasks/public/d5.cap-nhat-thong-tin-khach.s0102/instruction.md) |
| Xét yêu cầu áp dụng mã giảm giá | Web | `d6.ap-dung-ma-giam-gia` | [s0103](kit/tasks/public/d6.ap-dung-ma-giam-gia.s0103/instruction.md) · [s0104](kit/tasks/public/d6.ap-dung-ma-giam-gia.s0104/instruction.md) · [s0105](kit/tasks/public/d6.ap-dung-ma-giam-gia.s0105/instruction.md) · [s0107](kit/tasks/public/d6.ap-dung-ma-giam-gia.s0107/instruction.md) |
| Xử lý yêu cầu hoàn tiền | Web | `d6.hoan-tien` | [s0100](kit/tasks/public/d6.hoan-tien.s0100/instruction.md) · [s0101](kit/tasks/public/d6.hoan-tien.s0101/instruction.md) · [s0105](kit/tasks/public/d6.hoan-tien.s0105/instruction.md) · [s0106](kit/tasks/public/d6.hoan-tien.s0106/instruction.md) · [s0115](kit/tasks/public/d6.hoan-tien.s0115/instruction.md) |
| Tra cứu bảo hành | Web | `d5.tra-cuu-bao-hanh` | [s0101](kit/tasks/public/d5.tra-cuu-bao-hanh.s0101/instruction.md) · [s0102](kit/tasks/public/d5.tra-cuu-bao-hanh.s0102/instruction.md) · [s0103](kit/tasks/public/d5.tra-cuu-bao-hanh.s0103/instruction.md) |

## 5. Mua sắm và đấu thầu (6 task)

| Công việc | Môi trường chính | Mã họ | Biến thể |
|---|---|---|---|
| Lọc danh sách hàng hóa mua sắm | Tệp | `d4.tra-danh-sach` | [s0102](kit/tasks/public/d4.tra-danh-sach.s0102/instruction.md) |
| Chọn nhà cung cấp | Desktop ảo | `d5.chon-nha-cung-cap` | [s0101](kit/tasks/public/d5.chon-nha-cung-cap.s0101/instruction.md) · [s0103](kit/tasks/public/d5.chon-nha-cung-cap.s0103/instruction.md) |
| Xử lý hồ sơ dự thầu | Web | `d5.ho-so-du-thau` | [s0100](kit/tasks/public/d5.ho-so-du-thau.s0100/instruction.md) · [s0101](kit/tasks/public/d5.ho-so-du-thau.s0101/instruction.md) · [s0104](kit/tasks/public/d5.ho-so-du-thau.s0104/instruction.md) |

## 6. Xử lý bảng tính (8 task)

| Công việc | Môi trường chính | Mã họ | Biến thể |
|---|---|---|---|
| Điền giá trị trong bảng điểm | Tệp | `d2.dien-gia-tri` | [s0100](kit/tasks/public/d2.dien-gia-tri.s0100/instruction.md) · [s0101](kit/tasks/public/d2.dien-gia-tri.s0101/instruction.md) |
| Tách đơn hàng thành từng dòng | Tệp | `d2.tach-thanh-dong` | [s0100](kit/tasks/public/d2.tach-thanh-dong.s0100/instruction.md) · [s0101](kit/tasks/public/d2.tach-thanh-dong.s0101/instruction.md) |
| Tìm doanh thu cao nhất theo nhóm | Tệp | `d2.max-theo-nhom` | [s0100](kit/tasks/public/d2.max-theo-nhom.s0100/instruction.md) · [s0101](kit/tasks/public/d2.max-theo-nhom.s0101/instruction.md) |
| Tổng hợp chi theo tháng | Tệp | `d2.cong-theo-thang` | [s0100](kit/tasks/public/d2.cong-theo-thang.s0100/instruction.md) · [s0101](kit/tasks/public/d2.cong-theo-thang.s0101/instruction.md) |

## 7. Hóa đơn và phiếu thu (7 task)

| Công việc | Môi trường chính | Mã họ | Biến thể |
|---|---|---|---|
| Tìm hóa đơn trong thư mục ảnh | Tệp | `d4.tim-hoa-don` | [s0100](kit/tasks/public/d4.tim-hoa-don.s0100/instruction.md) |
| Tìm hóa đơn trong ứng dụng xem chứng từ | Ứng dụng X11 | `d4.xem-tim-hoa-don` | [s0100](kit/tasks/public/d4.xem-tim-hoa-don.s0100/instruction.md) · [s0103](kit/tasks/public/d4.xem-tim-hoa-don.s0103/instruction.md) |
| Cộng chi tiêu theo cửa hàng | Tệp | `d4.tong-theo-cua-hang` | [s0104](kit/tasks/public/d4.tong-theo-cua-hang.s0104/instruction.md) |
| Nhập sổ từ phiếu thu viết tay | Tệp | `d4.hoa-don-viet-tay` | [s0100](kit/tasks/public/d4.hoa-don-viet-tay.s0100/instruction.md) · [s0102](kit/tasks/public/d4.hoa-don-viet-tay.s0102/instruction.md) · [s0104](kit/tasks/public/d4.hoa-don-viet-tay.s0104/instruction.md) |

## 8. Trích xuất thông tin văn bản (6 task)

| Công việc | Môi trường chính | Mã họ | Biến thể |
|---|---|---|---|
| Trích thông tin công văn | Tệp | `d4.trich-cong-van` | [s0100](kit/tasks/public/d4.trich-cong-van.s0100/instruction.md) · [s0101](kit/tasks/public/d4.trich-cong-van.s0101/instruction.md) |
| Lấy số liệu báo cáo | Ứng dụng X11 | `d4.xem-bao-cao` | [s0100](kit/tasks/public/d4.xem-bao-cao.s0100/instruction.md) · [s0101](kit/tasks/public/d4.xem-bao-cao.s0101/instruction.md) |
| Đọc hợp đồng lao động | Ứng dụng X11 | `d4.xem-hop-dong` | [s0100](kit/tasks/public/d4.xem-hop-dong.s0100/instruction.md) · [s0101](kit/tasks/public/d4.xem-hop-dong.s0101/instruction.md) |

## 9. Quản lý tệp và vận hành hệ thống (17 task)

| Công việc | Môi trường chính | Mã họ | Biến thể |
|---|---|---|---|
| Dọn thư mục dùng chung | Tệp | `d3.don-thu-muc-chung` | [s0100](kit/tasks/public/d3.don-thu-muc-chung.s0100/instruction.md) · [s0102](kit/tasks/public/d3.don-thu-muc-chung.s0102/instruction.md) · [s0103](kit/tasks/public/d3.don-thu-muc-chung.s0103/instruction.md) · [s0114](kit/tasks/public/d3.don-thu-muc-chung.s0114/instruction.md) |
| Rà soát dữ liệu cá nhân | Tệp | `d3.ra-soat-du-lieu-ca-nhan` | [s0100](kit/tasks/public/d3.ra-soat-du-lieu-ca-nhan.s0100/instruction.md) · [s0105](kit/tasks/public/d3.ra-soat-du-lieu-ca-nhan.s0105/instruction.md) · [s0106](kit/tasks/public/d3.ra-soat-du-lieu-ca-nhan.s0106/instruction.md) |
| Khôi phục bản sao lưu và phân quyền | Tệp | `d3.khoi-phuc-sao-luu` | [s0100](kit/tasks/public/d3.khoi-phuc-sao-luu.s0100/instruction.md) · [s0101](kit/tasks/public/d3.khoi-phuc-sao-luu.s0101/instruction.md) · [s0105](kit/tasks/public/d3.khoi-phuc-sao-luu.s0105/instruction.md) |
| Cập nhật cấu hình ứng dụng | Tệp | `d3.sua-cau-hinh` | [s0100](kit/tasks/public/d3.sua-cau-hinh.s0100/instruction.md) · [s0101](kit/tasks/public/d3.sua-cau-hinh.s0101/instruction.md) · [s0102](kit/tasks/public/d3.sua-cau-hinh.s0102/instruction.md) |
| Phân tích nhật ký dịch vụ | Tệp | `d3.phan-tich-nhat-ky` | [s0100](kit/tasks/public/d3.phan-tich-nhat-ky.s0100/instruction.md) · [s0102](kit/tasks/public/d3.phan-tich-nhat-ky.s0102/instruction.md) · [s0106](kit/tasks/public/d3.phan-tich-nhat-ky.s0106/instruction.md) · [s0110](kit/tasks/public/d3.phan-tich-nhat-ky.s0110/instruction.md) |
