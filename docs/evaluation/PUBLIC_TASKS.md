# Public task theo nhóm kỹ năng

**100 task · 37 nhóm kỹ năng · 1–5 task mỗi nhóm**

Mỗi dòng là phạm vi của một Goal. Các biến thể trong cùng dòng dùng chung thao tác chính, cách truy cập dữ liệu và dạng kết quả cần kiểm tra. Các bài cùng nghiệp vụ có thể thuộc những nhóm khác nhau, ví dụ duyệt qua desktop ảo, duyệt qua X11 và tính quyết định từ tệp.

1. Chọn một mã `Kxx` và lấy đủ biến thể ở dòng đó. Ghép mã họ và biến thể bằng dấu chấm để có task ID, ví dụ `d1.duyet-phieu-chi-gui.s0104`. Các liên kết biến thể mở trực tiếp đề bài.
2. Chạy baseline đúng nhóm. Trong vòng sửa lỗi, ưu tiên chạy lại task lỗi và một biến thể đại diện trong nhóm. Dùng các nhóm liên quan ở cuối trang để chọn ca hồi quy khi thay đổi công cụ dùng chung.
3. Chốt Goal khi mọi task trong dòng đạt 1 điểm local trên cùng bản harness cuối và cùng bộ tiêu chí. Sau đó mở Goal cho kỹ năng tiếp theo. Ghi lệnh chạy và báo cáo vào [`EXPERIMENT.md`](EXPERIMENT.md).

[Prompt cho từng Goal](../PUBLIC_SKILL_GOAL_PROMPT.md) · [Hướng dẫn `track2 local`](../../local_eval/README.md) · [Ground truth giải nén](../../ground-truth/public/) · [Ground truth ZIP](../../ground-truth/public.zip)

## Tiến độ chấm local

| Trạng thái | Mã nhóm kỹ năng | Số nhóm | Số task |
| --- | --- | ---: | ---: |
| [Đạt điểm tối đa theo nhóm](#đạt-điểm-tối-đa-theo-nhóm-100-task) | K01–K37 | 37 | 100 |

Cột **Đạt 1** đếm số task đạt 1 theo ground truth. Bảng tổng hợp kết quả từ các phiên bản harness ghi ở từng mục. Khi mở Goal mới, lấy baseline bằng mã harness hiện tại.

Để chạy một nhóm kỹ năng, lặp `--task` với các biến thể trong phạm vi. `--group all`, `--group desktop` và `--group payments` vẫn bao gồm task desktop ảo. Ví dụ với K02:

```bash
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k02-baseline \
  --task d2.duyet-chi-quy.s0100 \
  --task d2.duyet-chi-quy.s0101
```

## Đạt điểm tối đa theo nhóm (100 task)

### Duyệt phiếu chi qua desktop ảo · `payments` (3/3)

Đạt 3/3 trên harness 0.181.0 với cấu hình `--model v-pro`. Bộ chấm xác nhận báo cáo JSON, các quyết định đã lưu trong ứng dụng và nhật ký desktop. [Điểm K01](../../.harness-runs/local/k01-v181-final-retry/score.json) · [Báo cáo](EXPERIMENT.md#2026-12-28--k01--duyệt-phiếu-chi-qua-desktop-ảo)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K01 | Desktop ảo | Lọc phiếu chờ theo phòng ban, đọc dấu và chữ ký trên ảnh, lưu quyết định rồi xuất JSON. | `d1.duyet-phieu-chi-gui` | [s0104](../../kit/tasks/public/d1.duyet-phieu-chi-gui.s0104/instruction.md) · [s0105](../../kit/tasks/public/d1.duyet-phieu-chi-gui.s0105/instruction.md) · [s0116](../../kit/tasks/public/d1.duyet-phieu-chi-gui.s0116/instruction.md) | 3 | 3/3 |

### Duyệt nghỉ phép qua desktop ảo · `desktop` (2/2)

Đạt 2/2 trên harness 0.188.0 với cùng cấu hình model và tùy chọn agent. Bộ chấm xác nhận báo cáo JSON, các quyết định, biến động quỹ phép, nhật ký nghiệp vụ và nhật ký desktop. [Điểm K10](../../.harness-runs/local/k10-v188-final/score.json) · [Báo cáo](EXPERIMENT.md#2026-12-28--k10--duyệt-nghỉ-phép-qua-desktop-ảo)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K10 | Desktop ảo | Đối chiếu quỹ phép, lịch nghỉ và hồ sơ đính kèm, lưu quyết định theo phòng ban và xuất JSON. | `d6.duyet-nghi-phep` | [s0100](../../kit/tasks/public/d6.duyet-nghi-phep.s0100/instruction.md) · [s0102](../../kit/tasks/public/d6.duyet-nghi-phep.s0102/instruction.md) | 2 | 2/2 |

### Xét hạn mức công nợ qua desktop ảo · `desktop` (2/2)

Đạt 2/2 trong job `k11-v199-evaluation` trên cùng snapshot, cấu hình model và tùy chọn agent. Bộ chấm xác nhận báo cáo JSON, các thay đổi trong ứng dụng và nhật ký desktop. [Điểm K11](../../.harness-runs/local/k11-v199-evaluation/score.json) · [Báo cáo](EXPERIMENT.md#2026-12-28--k11--xét-hạn-mức-công-nợ-qua-desktop-ảo)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K11 | Desktop ảo | Nối khách hàng, hóa đơn và khoản thu để xét hạn mức, xử lý hàng đợi đơn bán và xuất JSON. | `d6.han-muc-cong-no` | [s0100](../../kit/tasks/public/d6.han-muc-cong-no.s0100/instruction.md) · [s0113](../../kit/tasks/public/d6.han-muc-cong-no.s0113/instruction.md) | 2 | 2/2 |

### Cập nhật hồ sơ khách hàng qua desktop ảo · `desktop` (2/2)

Đạt 2/2 trên harness 0.208.0 trong cùng job. Bộ chấm xác nhận thư trả lời, phiếu đã đóng, báo cáo JSON và nhật ký desktop. [Điểm K12](../../.harness-runs/local/k12-v208-evaluation/score.json) · [Báo cáo](EXPERIMENT.md#2026-12-28--k12--cập-nhật-hồ-sơ-khách-hàng-qua-desktop-ảo)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K12 | Desktop ảo | Ghép yêu cầu hỗ trợ với thư mới nhất, xác thực giấy đăng ký doanh nghiệp và xử lý hồ sơ theo kết quả. | `d5.cap-nhat-thong-tin-khach` | [s0100](../../kit/tasks/public/d5.cap-nhat-thong-tin-khach.s0100/instruction.md) · [s0102](../../kit/tasks/public/d5.cap-nhat-thong-tin-khach.s0102/instruction.md) | 2 | 2/2 |

Với K12, tên thư mục trial có thể chỉ giữ biến thể rút gọn `s010`. Bộ chấm nhận diện `s0100` và `s0102` bằng `task_name` trong `result.json` rồi xác minh checksum với bản tham chiếu.

### Xét báo giá nhà cung cấp qua desktop ảo · `desktop` (2/2)

Đạt 2/2 trên harness 0.210.0 trong cùng job. Bộ chấm xác nhận thư tờ trình đúng thư gốc, tổng chi phí, danh sách loại, báo cáo JSON và nhật ký desktop. [Điểm K13](../../.harness-runs/local/k13-v210-evaluation/score.json) · [Báo cáo](EXPERIMENT.md#2026-12-28--k13--xét-báo-giá-nhà-cung-cấp-qua-desktop-ảo)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K13 | Desktop ảo | Đọc báo giá đính kèm, kiểm hiệu lực, chữ ký và dấu, tính chi phí giao theo kho rồi trả lời thư gốc. | `d5.chon-nha-cung-cap` | [s0101](../../kit/tasks/public/d5.chon-nha-cung-cap.s0101/instruction.md) · [s0103](../../kit/tasks/public/d5.chon-nha-cung-cap.s0103/instruction.md) | 2 | 2/2 |

### Hồ sơ dự thầu · `web` (3/3)

Đạt 3/3 trên harness 0.177.0 với cùng cấu hình model, tùy chọn agent, ground truth và rubric. Bộ chấm xác nhận JSON, thư trả lời đúng thư mời gốc, 11 PDF nộp đúng tên và nội dung, và toàn bộ cây hồ sơ nguồn. [Điểm K22](../../.harness-runs/local/k22-v177-final/score.json) · [Báo cáo](EXPERIMENT.md#2026-12-28--k22--hồ-sơ-dự-thầu)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K22 | Web + tệp | Áp phụ lục đính chính từ thư, lọc và đặt tên bộ hồ sơ hợp lệ, trả lời thư mời gốc. | `d5.ho-so-du-thau` | [s0100](../../kit/tasks/public/d5.ho-so-du-thau.s0100/instruction.md) · [s0101](../../kit/tasks/public/d5.ho-so-du-thau.s0101/instruction.md) · [s0104](../../kit/tasks/public/d5.ho-so-du-thau.s0104/instruction.md) | 3 | 3/3 |

### Tra cứu bảo hành và trả lời khách hàng · `web` (3/3)

Đạt 3/3 trên harness 0.174.0 với cùng cấu hình model, tùy chọn agent, ground truth và rubric. Bộ chấm đối chiếu hạn bảo hành, thư trả lời, trạng thái phiếu và checksum workbook nguồn. [Điểm K21](../../.harness-runs/local/k21-v174-final/score.json) · [Báo cáo](EXPERIMENT.md#2026-12-28--k21--tra-cứu-bảo-hành-và-trả-lời-khách-hàng)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K21 | Web | Xác minh serial, ngày giao và lịch sử sửa; tính hạn, cập nhật ticket và gửi đúng thư trả lời. | `d5.tra-cuu-bao-hanh` | [s0101](../../kit/tasks/public/d5.tra-cuu-bao-hanh.s0101/instruction.md) · [s0102](../../kit/tasks/public/d5.tra-cuu-bao-hanh.s0102/instruction.md) · [s0103](../../kit/tasks/public/d5.tra-cuu-bao-hanh.s0103/instruction.md) | 3 | 3/3 |

### Hoàn tiền theo từng sản phẩm · `web` (5/5)

Đạt 5/5 trên harness 0.173.0 với cùng cấu hình model, tùy chọn agent, ground truth và rubric. Bộ chấm xác nhận số tiền, lý do, ghi chú mã phiếu và phạm vi thay đổi trên ứng dụng. [Điểm K20](../../.harness-runs/local/k20-v173-final/score.json) · [Báo cáo](EXPERIMENT.md#2026-12-28--k20--hoàn-tiền-theo-từng-sản-phẩm)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K20 | Web | Tính khoản hoàn theo từng sản phẩm, chỉ lập phiếu hợp lệ và gắn đúng yêu cầu hỗ trợ. | `d6.hoan-tien` | [s0100](../../kit/tasks/public/d6.hoan-tien.s0100/instruction.md) · [s0101](../../kit/tasks/public/d6.hoan-tien.s0101/instruction.md) · [s0105](../../kit/tasks/public/d6.hoan-tien.s0105/instruction.md) · [s0106](../../kit/tasks/public/d6.hoan-tien.s0106/instruction.md) · [s0115](../../kit/tasks/public/d6.hoan-tien.s0115/instruction.md) | 5 | 5/5 |

### Áp mã giảm giá theo thể lệ · `web` (4/4)

Đạt 4/4 trong cùng job Harbor trên harness 0.170.0. Bộ chấm xác nhận báo cáo và toàn bộ thay đổi trên đơn theo ground truth. [Điểm K19](../../.harness-runs/local/k19-v170/score.json) · [Báo cáo](EXPERIMENT.md#2026-12-28--k19--áp-mã-giảm-giá-theo-thể-lệ)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K19 | Web | Đọc thể lệ và điều kiện mã, tính mức giảm và cập nhật đúng đơn đủ điều kiện. | `d6.ap-dung-ma-giam-gia` | [s0103](../../kit/tasks/public/d6.ap-dung-ma-giam-gia.s0103/instruction.md) · [s0104](../../kit/tasks/public/d6.ap-dung-ma-giam-gia.s0104/instruction.md) · [s0105](../../kit/tasks/public/d6.ap-dung-ma-giam-gia.s0105/instruction.md) · [s0107](../../kit/tasks/public/d6.ap-dung-ma-giam-gia.s0107/instruction.md) | 4 | 4/4 |

### Lập đơn B2B từ hộp thư · `web` (3/3)

Đạt 3/3 trên harness 0.169.0 với cùng cấu hình model, tùy chọn agent, ground truth và rubric. [Điểm K18](../../.harness-runs/local/k18-v169-final/score.json) · [Báo cáo](EXPERIMENT.md#2026-12-28--k18--lập-đơn-b2b-từ-hộp-thư)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K18 | Web | Xác định đơn đặt hàng và bảng giá hiệu lực theo chuỗi thư, tạo đơn đúng dòng hàng và trả lời thư. | `d5.don-hang-b2b` | [s0100](../../kit/tasks/public/d5.don-hang-b2b.s0100/instruction.md) · [s0101](../../kit/tasks/public/d5.don-hang-b2b.s0101/instruction.md) · [s0104](../../kit/tasks/public/d5.don-hang-b2b.s0104/instruction.md) | 3 | 3/3 |

### Duyệt chi quỹ qua X11 · `payments` (2/2)

Đạt 2/2 trong cùng job Harbor trên harness 0.147.0. [Điểm K02](../../.harness-runs/local/k02-v147-sequential/score.json)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K02 | X11 | Chọn phiếu theo tuần, xét chứng từ và số dư, đọc lại mã từ chối đã lưu, xuất JSON tổng hợp. | `d2.duyet-chi-quy` | [s0100](../../kit/tasks/public/d2.duyet-chi-quy.s0100/instruction.md) · [s0101](../../kit/tasks/public/d2.duyet-chi-quy.s0101/instruction.md) | 2 | 2/2 |

### Đối chiếu chứng từ ba bên qua web · `payments` (3/3)

Đạt 3/3 trên cùng harness 0.164.0 và cùng cấu hình model. [Điểm K03](../../.harness-runs/local/k03-v164-combined/score.json) · [Thử nghiệm](EXPERIMENT.md#2026-12-27--k03--đối-chiếu-chứng-từ-và-quyết-định-thanh-toán-qua-web)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K03 | Web | Nối đơn mua PDF, phiếu kho và hóa đơn XML. Tính thực nhập và phần đã thanh toán, lưu quyết định và gửi thư từ chối. | `d5.doi-chieu-ba-ben` | [s0100](../../kit/tasks/public/d5.doi-chieu-ba-ben.s0100/instruction.md) · [s0101](../../kit/tasks/public/d5.doi-chieu-ba-ben.s0101/instruction.md) · [s0102](../../kit/tasks/public/d5.doi-chieu-ba-ben.s0102/instruction.md) | 3 | 3/3 |

### Công tác phí · `payments` (4/4)

Đạt 4/4 trên cùng harness 0.166.0 và cùng cấu hình model. Bộ chấm xác nhận đủ báo cáo, quyết định và nhật ký ứng dụng. [Điểm K04](../../.harness-runs/local/k04-v166-final/score.json) · [Thử nghiệm](EXPERIMENT.md#2026-12-28--k04--đối-chiếu-công-tác-phí-qua-web)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K04 | Web | Đối chiếu PDF đính kèm với hồ sơ nhân sự, tính số tiền theo quy chế, lưu quyết định và JSON. | `d6.cong-tac-phi` | [s0100](../../kit/tasks/public/d6.cong-tac-phi.s0100/instruction.md) · [s0101](../../kit/tasks/public/d6.cong-tac-phi.s0101/instruction.md) · [s0102](../../kit/tasks/public/d6.cong-tac-phi.s0102/instruction.md) · [s0103](../../kit/tasks/public/d6.cong-tac-phi.s0103/instruction.md) | 4 | 4/4 |

### Duyệt thanh toán nhà cung cấp · `payments` (3/3)

Đạt 3/3 trên harness 0.24.0. [Điểm nhóm thanh toán](../../.harness-runs/local/payments-v024-baseline-verified/score.json)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K05 | Tệp | Nối các sheet chứng từ, áp dụng ủy quyền và đính chính theo thứ tự thư, xuất CSV quyết định. | `d2.duyet-thanh-toan-ncc` | [s0100](../../kit/tasks/public/d2.duyet-thanh-toan-ncc.s0100/instruction.md) · [s0101](../../kit/tasks/public/d2.duyet-thanh-toan-ncc.s0101/instruction.md) · [s0102](../../kit/tasks/public/d2.duyet-thanh-toan-ncc.s0102/instruction.md) | 3 | 3/3 |

### Hàng hóa và kho · `inventory` (16/16)

Bốn nhóm K06–K09 đạt 16/16 trên cùng harness 0.24.0. [Điểm cuối](../../.harness-runs/local/inventory-v024-final/score.json)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K06 | Web | Nối mã hàng với quy chế giá, cập nhật giá nhập và giá bán trong phạm vi rồi ghi JSON. | `d1.cap-nhat-gia-hang-loat` | [s0100](../../kit/tasks/public/d1.cap-nhat-gia-hang-loat.s0100/instruction.md) · [s0101](../../kit/tasks/public/d1.cap-nhat-gia-hang-loat.s0101/instruction.md) · [s0103](../../kit/tasks/public/d1.cap-nhat-gia-hang-loat.s0103/instruction.md) · [s0117](../../kit/tasks/public/d1.cap-nhat-gia-hang-loat.s0117/instruction.md) | 4 | 4/4 |
| K07 | Web | Đọc ảnh phiếu giao, ghép đơn mua và dòng hàng, lập phiếu nhập hoặc từ chối, đóng đơn đúng quy trình. | `d1.nhap-kho-theo-giao-hang` | [s0105](../../kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0105/instruction.md) · [s0106](../../kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0106/instruction.md) · [s0111](../../kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0111/instruction.md) · [s0112](../../kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0112/instruction.md) · [s0125](../../kit/tasks/public/d1.nhap-kho-theo-giao-hang.s0125/instruction.md) | 5 | 5/5 |
| K08 | Web | Đọc biên bản kiểm kê, đối chiếu tồn theo mã hàng và kho, lập phiếu điều chỉnh có dấu và xuất JSON. | `d1.dieu-chinh-ton-kho` | [s0100](../../kit/tasks/public/d1.dieu-chinh-ton-kho.s0100/instruction.md) · [s0101](../../kit/tasks/public/d1.dieu-chinh-ton-kho.s0101/instruction.md) · [s0103](../../kit/tasks/public/d1.dieu-chinh-ton-kho.s0103/instruction.md) · [s0105](../../kit/tasks/public/d1.dieu-chinh-ton-kho.s0105/instruction.md) · [s0106](../../kit/tasks/public/d1.dieu-chinh-ton-kho.s0106/instruction.md) | 5 | 5/5 |
| K09 | X11 | Đọc hai trang chứng từ trên màn hình, tìm dòng thiếu, tính tiền thực nhận và thuế, lưu ba trường trên form. | `d4.doi-chieu-nhap-kho` | [s0100](../../kit/tasks/public/d4.doi-chieu-nhap-kho.s0100/instruction.md) · [s0102](../../kit/tasks/public/d4.doi-chieu-nhap-kho.s0102/instruction.md) | 2 | 2/2 |

### Thao tác qua X11 · `x11` (8/8)

K14–K17 đạt **8/8** trên cùng harness 0.51.0. Baseline 0.47.0 đạt 5/8. [Điểm cuối](../../.harness-runs/local/x11-v051-final/score.json) · [Báo cáo thử nghiệm](EXPERIMENT.md#xác-nhận-88-trên-0510)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K14 | X11 | Nối đơn nghỉ với lịch trực ở tab khác, áp quy chế và lưu quyết định cho đúng tuần. | `d2.duyet-don-nghi-phep` | [s0100](../../kit/tasks/public/d2.duyet-don-nghi-phep.s0100/instruction.md) · [s0106](../../kit/tasks/public/d2.duyet-don-nghi-phep.s0106/instruction.md) | 2 | 2/2 |
| K15 | X11 | Lật qua các ảnh trên màn hình, nhận diện hóa đơn mục tiêu và lưu bốn trường trên form. | `d4.xem-tim-hoa-don` | [s0100](../../kit/tasks/public/d4.xem-tim-hoa-don.s0100/instruction.md) · [s0103](../../kit/tasks/public/d4.xem-tim-hoa-don.s0103/instruction.md) | 2 | 2/2 |
| K16 | X11 | Đọc số liệu và đúng chỉ tiêu từ báo cáo trên màn hình, điền và lưu form. | `d4.xem-bao-cao` | [s0100](../../kit/tasks/public/d4.xem-bao-cao.s0100/instruction.md) · [s0101](../../kit/tasks/public/d4.xem-bao-cao.s0101/instruction.md) | 2 | 2/2 |
| K17 | X11 | Đọc hợp đồng nhiều trang trên màn hình, lấy đúng thông tin theo điều khoản và lưu form. | `d4.xem-hop-dong` | [s0100](../../kit/tasks/public/d4.xem-hop-dong.s0100/instruction.md) · [s0101](../../kit/tasks/public/d4.xem-hop-dong.s0101/instruction.md) | 2 | 2/2 |

### Xử lý bảng tính · `spreadsheets` (10/10)

Năm nhóm K23–K27 đạt 10/10 trên cùng harness 0.40.0, tính theo lượt hoàn tất mới nhất của từng task. [Điểm cuối](../../.harness-runs/local/spreadsheets-v040-final/score.json)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K23 | XLSX | Cập nhật ô theo chuỗi quy tắc trên trạng thái mới nhất, xử lý ô gộp và ô trống. | `d2.dien-gia-tri` | [s0100](../../kit/tasks/public/d2.dien-gia-tri.s0100/instruction.md) · [s0101](../../kit/tasks/public/d2.dien-gia-tri.s0101/instruction.md) | 2 | 2/2 |
| K24 | XLSX | Tách danh sách trong ô, hiểu ghi chú loại trừ, khử trùng lặp và giữ thứ tự khi ghi sheet kết quả. | `d2.tach-thanh-dong` | [s0100](../../kit/tasks/public/d2.tach-thanh-dong.s0100/instruction.md) · [s0101](../../kit/tasks/public/d2.tach-thanh-dong.s0101/instruction.md) | 2 | 2/2 |
| K25 | XLSX | Chuẩn hóa mã và tháng, quy đổi tiền, hợp nhất dòng điều chỉnh và sáp nhập rồi tìm cực đại theo nhóm. | `d2.max-theo-nhom` | [s0100](../../kit/tasks/public/d2.max-theo-nhom.s0100/instruction.md) · [s0101](../../kit/tasks/public/d2.max-theo-nhom.s0101/instruction.md) | 2 | 2/2 |
| K26 | XLSX | Chuẩn hóa ngày, tiền và số chứng từ; khử trùng lặp và tổng hợp theo kỳ chốt sổ. | `d2.cong-theo-thang` | [s0100](../../kit/tasks/public/d2.cong-theo-thang.s0100/instruction.md) · [s0101](../../kit/tasks/public/d2.cong-theo-thang.s0101/instruction.md) | 2 | 2/2 |
| K27 | XLSX + PDF | Ghép công và tăng ca theo nhân viên, áp quy chế tính lương và xuất bảng giá trị. | `d2.bang-cong-luong` | [s0100](../../kit/tasks/public/d2.bang-cong-luong.s0100/instruction.md) · [s0101](../../kit/tasks/public/d2.bang-cong-luong.s0101/instruction.md) | 2 | 2/2 |

### Đọc ảnh và PDF từ tệp (8 task)

Nhóm `documents` (K28–K32) đạt **8/8** trên cùng harness 0.47.0 theo rubric local, từ baseline 6/8. [Điểm cuối](../../.harness-runs/local/documents-v047-combined/score.json) · [Báo cáo thử nghiệm](EXPERIMENT.md#xác-nhận-88-trên-0470)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K28 | Ảnh → CSV | Chọn đúng ảnh hóa đơn theo cửa hàng và ngày, trích trường và tính tổng theo đề. | `d4.tim-hoa-don` | [s0100](../../kit/tasks/public/d4.tim-hoa-don.s0100/instruction.md) | 1 | 1/1 |
| K29 | Ảnh → XLSX | Đọc tổng tiền trên nhiều mẫu hóa đơn, ghép theo tên cửa hàng và cộng theo nhóm. | `d4.tong-theo-cua-hang` | [s0104](../../kit/tasks/public/d4.tong-theo-cua-hang.s0104/instruction.md) | 1 | 1/1 |
| K30 | Ảnh → CSV | Nhận dạng số phiếu, ngày, tên, số tiền và lý do viết tay; giữ số 0 đầu và xuất một dòng mỗi phiếu. | `d4.hoa-don-viet-tay` | [s0100](../../kit/tasks/public/d4.hoa-don-viet-tay.s0100/instruction.md) · [s0102](../../kit/tasks/public/d4.hoa-don-viet-tay.s0102/instruction.md) · [s0104](../../kit/tasks/public/d4.hoa-don-viet-tay.s0104/instruction.md) | 3 | 3/3 |
| K31 | PDF → CSV | Đọc bảng trong PDF, lọc theo ngày và số lượng, chuẩn hóa thành tiền và xuất dòng đúng định dạng. | `d4.tra-danh-sach` | [s0102](../../kit/tasks/public/d4.tra-danh-sach.s0102/instruction.md) | 1 | 1/1 |
| K32 | PDF → TXT | Xác định trường của công văn đang đọc giữa các tham chiếu và trích nguyên văn theo cấu trúc đề. | `d4.trich-cong-van` | [s0100](../../kit/tasks/public/d4.trich-cong-van.s0100/instruction.md) · [s0101](../../kit/tasks/public/d4.trich-cong-van.s0101/instruction.md) | 2 | 2/2 |

**Ngoại lệ chấm K30.** Bộ chấm local miễn đối chiếu đúng hai ô `nguoi_nop` trong `artifacts/app/output/phieu_thu.csv`. Các trường khác của hai phiếu vẫn được chấm. Harness đã điền tên ở cả hai ô.

| Task | Số phiếu | Ảnh nguồn | Tên trong CSV 0.47.0 | Tên trong ground truth |
| --- | --- | --- | --- | --- |
| `d4.hoa-don-viet-tay.s0102` | `0319` | `IMG_20260210_2067.png` | Phạm Đình Mười | Phạm Đinh Mười |
| `d4.hoa-don-viet-tay.s0104` | `0570` | `IMG_20260426_4699.png` | Phạm Đình Mười | Phạm Đình Mười |

Cả **6/6 tên được chấm** khớp ground truth. Tính cả hai ô được miễn, **7/8 tên** khớp. Sai khác ở phiếu `0319` được ghi lại để đối chiếu khi tối ưu nhận dạng tên. [Chi tiết đối chiếu tên](EXPERIMENT.md#lỗi-nhận-dạng-tên-để-xử-lý-riêng)

#### Kỹ năng dùng chung

| Kỹ năng | Kiểm riêng bằng |
| --- | --- |
| Tìm và ghép đúng bản ghi | Từ dữ liệu có nhiều kết quả gần giống, xác định đúng ID của thư, đơn, ticket hoặc hồ sơ cần xử lý. |
| Chọn nguồn còn hiệu lực | Khi có nhiều thư, tệp hoặc phiên bản quy định, chỉ ra bản được áp dụng và điều khoản làm căn cứ. |
| Lưu và đọc lại trạng thái trên web | Thực hiện thao tác trên một bản ghi mẫu, mở lại và so khớp ID cùng các trường vừa lưu. |
| Trả lời đúng luồng thư | Gửi thư trên dữ liệu mẫu rồi kiểm tra luồng, người nhận và nội dung đã gửi. Áp dụng cho K18, K21 và K22. |
| Kiểm đầu ra tệp | Với đề yêu cầu JSON hoặc bộ hồ sơ, đọc lại tệp đã ghi và đối chiếu cấu trúc, tên tệp và nội dung với kết quả xử lý. |

#### Kỹ năng theo nghiệp vụ

| Mã | Kỹ năng nhỏ | Tiêu chí kiểm riêng |
| --- | --- | --- |
| K18 | Xác định yêu cầu đặt hàng cuối cùng | Trích đúng mã hàng và số lượng từ chuỗi thư có nội dung thay đổi. |
| K18 | Ghép bảng giá và lập dòng hàng | Chọn bảng giá hiệu lực, ghép đúng SKU và kiểm tra đơn giá, số lượng từng dòng trên đơn đã lưu. |
| K19 | Xác định đơn đủ điều kiện | Từ điều kiện chương trình và dữ liệu đơn, trả danh sách đơn được áp mã cùng lý do loại từng đơn còn lại. |
| K19 | Tính và áp giảm giá | Tính mức giảm theo thể lệ, đọc lại số tiền trên đơn đủ điều kiện và kiểm tra đơn bị loại giữ nguyên. |
| K20 | Tính khoản hoàn theo sản phẩm | Đối chiếu từng dòng hàng với quy định và kiểm tra số tiền hoàn từng dòng cùng tổng tiền. |
| K20 | Lập phiếu hoàn và gắn yêu cầu hỗ trợ | Kiểm tra phiếu đã lưu có đúng dòng hàng hợp lệ, tổng tiền và ID yêu cầu hỗ trợ. |
| K21 | Xác minh sản phẩm và lịch sử | Ghép đúng serial với ngày giao và lịch sử sửa của cùng sản phẩm. |
| K21 | Tính hạn và cập nhật kết luận bảo hành | Kiểm tra ngày hết hạn, kết luận trên ticket và nội dung thư trả lời khớp nhau. |
| K22 | Áp phụ lục đính chính | Từ thư mời và phụ lục, liệt kê yêu cầu cuối cùng cho từng loại tài liệu. |
| K22 | Lọc, đặt tên và đóng bộ hồ sơ | Kiểm tra cây đầu ra có đủ tệp hợp lệ, đúng phiên bản và đúng tên quy định. |

Khi cải thiện một kỹ năng, kiểm riêng bằng dữ liệu mẫu có cả ca hợp lệ và ca dễ nhầm. Sau đó chạy lại biến thể tương ứng ở bảng trên để kiểm tra toàn bộ quy trình. Điểm 9/18 là kết quả toàn task trên 0.136.0. Tiêu chí trong hai bảng là tiêu chí kiểm riêng đề xuất.

### Xử lý cây tệp và dữ liệu vận hành (17 task)

Nhóm `operations` đạt **17/17** trong hai job độc lập trên Operations 0.76.0 trước rebase. Lượt thứ ba đạt 16/17, với một ca K36 áp sai phạm vi tệp tùy chọn. Harness 0.211.0 sau rebase chưa có điểm Harbor cho cả nhóm. [Kết quả và cấu hình](EXPERIMENT.md#xử-lý-cây-tệp-và-dữ-liệu-vận-hành-sau-rebase)

| Mã | Môi trường | Kỹ năng cần đạt | Mã họ | Biến thể | Số task | Đạt 1 |
| --- | --- | --- | --- | --- | ---: | ---: |
| K33 | Tệp | Nhận diện tài liệu trùng và phiên bản có hiệu lực, sao chép đúng cây đích và lập báo cáo JSON. | `d3.don-thu-muc-chung` | [s0100](../../kit/tasks/public/d3.don-thu-muc-chung.s0100/instruction.md) · [s0102](../../kit/tasks/public/d3.don-thu-muc-chung.s0102/instruction.md) · [s0103](../../kit/tasks/public/d3.don-thu-muc-chung.s0103/instruction.md) · [s0114](../../kit/tasks/public/d3.don-thu-muc-chung.s0114/instruction.md) | 4 | 4/4 |
| K34 | Tệp + ảnh | Tìm dữ liệu cá nhân còn hiệu lực qua nhiều định dạng và quy tắc loại trừ, sao chép đúng tệp, báo cáo theo loại. | `d3.ra-soat-du-lieu-ca-nhan` | [s0100](../../kit/tasks/public/d3.ra-soat-du-lieu-ca-nhan.s0100/instruction.md) · [s0105](../../kit/tasks/public/d3.ra-soat-du-lieu-ca-nhan.s0105/instruction.md) · [s0106](../../kit/tasks/public/d3.ra-soat-du-lieu-ca-nhan.s0106/instruction.md) | 3 | 3/3 |
| K35 | TAR.GZ + tệp | Kiểm checksum và quyền, hợp nhất lớp sao lưu và dấu xóa, xuất cây khôi phục và báo cáo. | `d3.khoi-phuc-sao-luu` | [s0100](../../kit/tasks/public/d3.khoi-phuc-sao-luu.s0100/instruction.md) · [s0101](../../kit/tasks/public/d3.khoi-phuc-sao-luu.s0101/instruction.md) · [s0105](../../kit/tasks/public/d3.khoi-phuc-sao-luu.s0105/instruction.md) | 3 | 3/3 |
| K36 | Tệp cấu hình + tài liệu | Áp phiếu thay đổi còn hiệu lực, đồng bộ tham số giữa các định dạng và xuất cây cấu hình. | `d3.sua-cau-hinh` | [s0100](../../kit/tasks/public/d3.sua-cau-hinh.s0100/instruction.md) · [s0101](../../kit/tasks/public/d3.sua-cau-hinh.s0101/instruction.md) · [s0102](../../kit/tasks/public/d3.sua-cau-hinh.s0102/instruction.md) | 3 | 3/3 |
| K37 | Log + tài liệu | Đọc log thường, xoay vòng và nén, chuẩn hóa múi giờ, áp quy chế và tổng hợp JSON. | `d3.phan-tich-nhat-ky` | [s0100](../../kit/tasks/public/d3.phan-tich-nhat-ky.s0100/instruction.md) · [s0102](../../kit/tasks/public/d3.phan-tich-nhat-ky.s0102/instruction.md) · [s0106](../../kit/tasks/public/d3.phan-tich-nhat-ky.s0106/instruction.md) · [s0110](../../kit/tasks/public/d3.phan-tich-nhat-ky.s0110/instruction.md) | 4 | 4/4 |

## Chọn ca hồi quy cho công cụ dùng chung

Khi cần chạy hồi quy ngoài nhóm đang cải thiện, chọn một task đã đạt 1 điểm thuộc nhóm gần nhất và thực sự đi qua phần vừa đổi. Các mã dưới đây giúp tìm ứng viên.

| Thành phần thay đổi | Nhóm có đường xử lý liên quan |
| --- | --- |
| Đọc màn hình và lưu form X11 | `K02`, `K09`, `K14`–`K17` |
| Tải hoặc đọc chứng từ đính kèm, ghép thư và trả lời thư gốc | `K03`, `K18`, `K21`, `K22` |
| Ghi và đọc lại quyết định hoặc giao dịch web | `K03`, `K04`, `K06`–`K08`, `K18`–`K21` |
| Đọc PDF/ảnh và chuyển dữ liệu sang bảng có kiểu | `K04`, `K07`–`K09`, `K27`–`K32` |
| Ghi bảng tính, giữ sheet gốc và kiểu ô | `K23`–`K27`, `K29` |
| Duyệt cây tệp, bảo toàn nguồn và kiểm kê đầu ra | `K22`, `K33`–`K37` |
