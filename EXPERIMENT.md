# Thử nghiệm harness

## 2026-12-26 · Đọc ảnh và PDF từ tệp K28–K32

Phạm vi gồm 8 task. Bộ chấm trên host kiểm định dạng CSV, XLSX và TXT, so nội dung với ground truth và kiểm SHA-256 PDF ở ba task yêu cầu giữ nguyên nguồn. Cả ba PDF tham chiếu có checksum khớp đầu vào trong kit. Rubric giữ số 0 đầu của mã phiếu, áp hai ngoại lệ `nguoi_nop` từ `PUBLIC_TASKS.md` và giữ nguyên hoa thường của tên cửa hàng trong XLSX. Kiểm thử gồm đầu ra đúng, sai, tương đương và bị thiếu. LibreOffice chạy trong container không có mạng đã chấp nhận công thức đúng và phát hiện công thức sai. Bộ chấm đạt 32 kiểm thử. [Kiểm tra ground truth 8/8](.harness-runs/local/documents-reference-verified/score.json)

Baseline 0.40.0 đạt **6/8 (75%)**. Job chạy với `-n 2`, tối đa 24 yêu cầu mỗi task, V Swift mặc định và V Pro bổ trợ, cho phép cả ba model theo hạn mức gateway. Mã agent có SHA-256 `0f137e9742f8ce26e97d20ed5a1acadfe1e82edbd462d78749b597e33fc2db2d`. Job mất 13 phút 14 giây. Trung vị pha agent là 180,5 giây và pha dài nhất là 305,6 giây. Có 124 yêu cầu, 1.145.566 token, 7 timeout, 0 lỗi 429 và 62,7 giây chờ cấp hạn mức cộng qua các trial. [Điểm baseline](.harness-runs/local/documents-v040-baseline/score.json)

- Phiếu viết tay `s0102` đọc nhầm một chữ số cuối trong số phiếu. Danh sách và số tiền của hai phiếu còn lại khớp. Agent mở từng ảnh và vùng cắt qua nhiều lượt, gặp ba timeout và dùng hết 24 yêu cầu. [Trajectory](.harness-runs/local/documents-v040-baseline/jobs/public/d4.hoa-don-viet-tay.s0102__VBQqCjh/agent/trajectory.json)
- Phiếu viết tay `s0104` lưu sai tên người nộp ở một phiếu. Ở một phiếu khác, agent áp dụng đúng quy tắc ưu tiên số tiền bằng chữ, nhưng đọc nhầm một từ chỉ hàng trăm nghìn. Các lần phóng to sau khi ghi CSV chủ yếu tập trung vào phiếu sai số tiền, chưa đối soát lại tên sai. [Trajectory](.harness-runs/local/documents-v040-baseline/jobs/public/d4.hoa-don-viet-tay.s0104__QnmkFot/agent/trajectory.json)
- Hai PDF công văn đều là scan năm trang. Agent tìm được tên ký ở trang cuối sau khi thử OCR ở cả năm trang hoặc xem thêm các trang giữa. PDF danh sách hàng có lớp chữ và được xử lý trong sáu yêu cầu. [Trajectory công văn s0100](.harness-runs/local/documents-v040-baseline/jobs/public/d4.trich-cong-van.s0100__ZqrYivX/agent/trajectory.json) · [Trajectory công văn s0101](.harness-runs/local/documents-v040-baseline/jobs/public/d4.trich-cong-van.s0101__8S6M7ds/agent/trajectory.json)

0.41.0 mở trước nguồn tài liệu nêu trong đề khi đầu ra là tệp bảng hoặc văn bản cục bộ. Agent nhận danh sách nguồn và tối đa bốn ảnh đầu. Với một PDF được chỉ định rõ có lượt trích đầu rỗng, agent nhận ảnh trang đầu và trang cuối kèm số trang. Prompt yêu cầu đọc riêng mã, tên, số tiền bằng số và số tiền bằng chữ ở biểu mẫu viết tay. Công cụ `write_outputs` có sẵn từ lượt đầu để ghi và mở lại tệp. Kiểm thử mock gateway xác nhận nhóm ảnh được giới hạn và trang PDF có nhãn trong yêu cầu model. Trajectory ghi đường dẫn, số trang và thông tin vùng quan sát. Bộ kiểm thử harness đạt 115 ca. Chấm lại artifact bảng lương K27 đi qua hàm so tệp nguồn dùng chung vẫn đạt 1. [Hồi quy bộ chấm](.harness-runs/local/documents-host-payroll-regression/score.json)

Ở 0.41.0, công văn `s0101` đạt 1 trong 17,2 giây với ba yêu cầu. Baseline cần 228,9 giây và 14 yêu cầu. Phiếu `s0104` sửa đúng số tiền bằng chữ trong 7 yêu cầu, nhưng vẫn sai tên người nộp. Agent kiểm lại tên của phiếu khác và số tiền của phiếu có tên sai. [Trajectory công văn](.harness-runs/local/documents-v041-diagnosis/jobs/public/d4.trich-cong-van.s0101__ptk5TBK/agent/trajectory.json) · [Trajectory phiếu s0104](.harness-runs/local/documents-v041-diagnosis/jobs/public/d4.hoa-don-viet-tay.s0104__EMwSMNZ/agent/trajectory.json)

0.42.0 lưu bản chép ngay sau khi mở nhóm ảnh đầu, giữ đường dẫn đi kèm mã, tên và số tiền. Ảnh toàn cảnh biểu mẫu viết tay có thước pixel để chọn vùng. Harness xử lý tối đa bốn lần mở ảnh hoặc vùng cắt thành công trong một lượt đọc tệp. Prompt đối soát yêu cầu đọc riêng các mã và tên đã ghi. Kiểm thử với image Track 2 kiểm kích thước ảnh có thước, vùng cắt theo tọa độ gốc và đường kết xuất thước X11 dùng chung. Bộ kiểm thử harness đạt 118 ca.

| Lượt chẩn đoán | Đạt 1 | Song song | Thời gian job (giây) | Yêu cầu | Token | Timeout | 429 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.41.0 | 1/3 | 2 | 421,6 | 34 | 473.671 | 2 | 0 |
| 0.42.0 | 1/2 | 2 | 255,2 | 16 | 117.521 | 3 | 0 |

0.41.0 còn ghi các dòng không có trong ảnh ở phiếu `s0102` sau khi chuyển qua nhiều vùng cắt mà chưa lưu bản chép. 0.42.0 đạt 1 ở phiếu `s0104` trong 63,8 giây với năm yêu cầu, sửa đúng cả tên và số tiền. Phiếu `s0102` đọc đúng cả ba mã và các giá trị tiền, còn sai tên người nộp ở một dòng. Trial này có ba timeout. [Chẩn đoán 0.41.0](.harness-runs/local/documents-v041-diagnosis/score.json) · [Chẩn đoán 0.42.0](.harness-runs/local/documents-v042-diagnosis/score.json) · [Trajectory phiếu s0102](.harness-runs/local/documents-v042-diagnosis/jobs/public/d4.hoa-don-viet-tay.s0102__29SGm3t/agent/trajectory.json)

Một lần chạy riêng `s0102` với snapshot 0.42.0 và `-n 1` vẫn sai cùng tên. Pha agent mất 160,4 giây với 6 yêu cầu, 47.842 token, một timeout và 0 lỗi 429. 0.43.0 thử đọc lại vùng chữ sau khi lưu, với một yêu cầu riêng chỉ nhận ảnh phóng to. Agent chọn nhầm vùng lý do ở `s0102` và bản chép kiểm chứa dữ liệu không có trong ảnh. Hai trial 0.43.0 còn sai tên người nộp, với 16 yêu cầu, 126.802 token, một timeout và 0 lỗi 429 trong job 153,9 giây với `-n 2`. [Chạy lại 0.42.0](.harness-runs/local/documents-v042-handwriting-retry/score.json) · [Chẩn đoán 0.43.0](.harness-runs/local/documents-v043-diagnosis/score.json)

0.44.0 bổ sung phần trên và dưới có chồng lấn cho `view_image`, giúp mở vùng có tên mà không cần đoán tọa độ chính xác. Lượt đọc lại riêng chỉ nhận vùng phóng to và yêu cầu chép đúng một trường nhìn thấy trên mỗi ảnh. Hai lượt đối soát có giới hạn 3.072 token đầu ra mỗi lượt. Bộ kiểm thử đạt 119 ca, bao gồm kiểm phép cắt và kiểm ngữ cảnh đọc lại qua mock gateway.

Chẩn đoán 0.44.0 chạy với `-n 2`, mất 123,9 giây, dùng 11 yêu cầu và 63.732 token, ghi hai timeout và 0 lỗi 429. Phiếu `s0104` đạt 1. Phiếu `s0102` đạt 0 vì tên người nộp sai ở phiếu `0321`, trong khi ngoại lệ của biến thể này chỉ áp dụng cho `0319`. Yêu cầu chọn vùng ảnh ở lượt đối soát bị timeout, sau đó agent đọc lại CSV. Lỗi tên được ghi lại theo yêu cầu cập nhật của Goal. [Điểm chẩn đoán 0.44.0](.harness-runs/local/documents-v044-diagnosis/score.json) · [Trajectory phiếu s0102](.harness-runs/local/documents-v044-diagnosis/jobs/public/d4.hoa-don-viet-tay.s0102__CMpoREZ/agent/trajectory.json)

Điểm gộp 0.44.0 là 6/8. Phiếu `s0100` vẫn đọc `0481` thành `0451` sau khi chạy lại. Bản 0.45.0 mở trước một ảnh viết tay và đưa từng ảnh mới vào lượt chép riêng. Trial `s0100` đọc đúng hai mã, lý do và tên, còn sai số tiền ở phiếu `0480`. Trajectory cho thấy agent đã ghi bản chép cho ảnh thứ hai trước khi nhìn thấy ảnh rồi xử lý như một phiếu trùng. Trial mất 127,3 giây, dùng 14 yêu cầu và 127.593 token, ghi 0 timeout và 0 lỗi 429. [Điểm gộp 0.44.0](.harness-runs/local/documents-v044-combined/score.json) · [Lượt 0.45.0](.harness-runs/local/documents-v045-receipt/score.json)

0.46.0 theo dõi ảnh viết tay đã mở, từ chối bản chép dẫn ảnh chưa xem và nhắc mở nguồn còn thiếu. Một ảnh mới vẫn được chép sau khi agent đã tạo bản đầu ra. Kiểm thử bao phủ việc mỗi lượt nhận một ảnh viết tay và bản chép ảnh chưa xem không được lưu. Hai lượt `s0100` sửa được mã và số tiền nhưng còn lỗi ở lý do nộp. [Lượt chạy song song](.harness-runs/local/documents-v046-receipts/score.json) · [Lượt chạy lại riêng](.harness-runs/local/documents-v046-receipt-retry/score.json)

0.47.0 yêu cầu giữ đủ từng từ ở phần lý do và đối chiếu lại nét, dấu, ngữ cảnh nghiệp vụ khi lần đọc đầu cho một cụm khó hiểu. Agent đọc lại vùng chữ, sửa CSV và mở lại tệp. Phiếu `s0100` đạt 1 trong 99,5 giây với 8 yêu cầu, 0 timeout và 0 lỗi 429. Kiểm thử chạy qua 119 ca harness và 32 ca bộ chấm. [Lượt kiểm tra 0.47.0](.harness-runs/local/documents-v047-receipt/score.json)

### Xác nhận 8/8 trên 0.47.0

Hai job có cùng SHA-256 mã agent `b78ebd95a179fbd9046712a56cf89f0712d3b06c1eb3dbf06000e770e8da2958`, trùng với mã trong `src/personal_harness`. Cả hai dùng V Swift mặc định, V Pro bổ trợ, cho phép chuyển giữa ba model VNPT theo hạn mức và tối đa 24 yêu cầu mỗi task. Báo cáo gộp bằng `--latest-completed` giữ đủ tám trial của 0.47.0. Baseline và báo cáo gộp có cùng checksum bộ chấm, quy tắc tài liệu và manifest ground truth. [Điểm baseline](.harness-runs/local/documents-v040-baseline/score.json) · [Điểm gộp 0.47.0](.harness-runs/local/documents-v047-combined/score.json)

| Task | Baseline 0.40.0 | Final 0.47.0 | Pha agent baseline (giây) | Pha agent final (giây) |
| --- | ---: | ---: | ---: | ---: |
| `d4.tim-hoa-don.s0100` | 1 | 1 | 193,8 | 256,7 |
| `d4.tong-theo-cua-hang.s0104` | 1 | 1 | 183,9 | 79,7 |
| `d4.hoa-don-viet-tay.s0100` | 1 | 1 | 51,2 | 99,5 |
| `d4.hoa-don-viet-tay.s0102` | 0 | 1 | 305,6 | 143,1 |
| `d4.hoa-don-viet-tay.s0104` | 0 | 1 | 177,0 | 91,4 |
| `d4.tra-danh-sach.s0102` | 1 | 1 | 31,5 | 40,1 |
| `d4.trich-cong-van.s0100` | 1 | 1 | 92,6 | 97,7 |
| `d4.trich-cong-van.s0101` | 1 | 1 | 228,9 | 114,5 |
| **Tỷ lệ đạt** | **6/8 (75%)** | **8/8 (100%)** | | |

| Model | Yêu cầu baseline | Token baseline | Timeout baseline | Yêu cầu final | Token final | Timeout final |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| V Flash | 40 | 387.622 | 1 | 5 | 58.259 | 0 |
| V Swift | 52 | 479.552 | 1 | 30 | 255.589 | 0 |
| V Pro | 32 | 278.392 | 5 | 26 | 207.887 | 1 |
| **Tổng** | **124** | **1.145.566** | **7** | **61** | **521.735** | **1** |

Job cuối chạy riêng `s0100` với `-n 1` trong 118,8 giây và chạy bảy task còn lại với `-n 2` trong 540,6 giây. Trung vị pha agent giảm từ 180,5 xuống 98,6 giây. Pha dài nhất là 256,7 giây. Final ghi một timeout, một lỗi kết nối và 0 lỗi 429. Tổng thời gian chờ cấp hạn mức là 0,1 giây, so với 62,7 giây ở baseline. Số token lấy từ phản hồi có trường usage. [Điểm job chạy riêng](.harness-runs/local/documents-v047-receipt/score.json) · [Điểm job bảy task](.harness-runs/local/documents-v047-remaining/score.json)

Kiểm thử harness bao phủ các nhánh đọc tệp cũ, đọc theo nhóm, đọc từng ảnh viết tay, timeout và luồng web/desktop. Kiểm thử trong image Track 2 xác nhận phép cắt theo tọa độ gốc, thước X11 dùng chung và phần ảnh trên/dưới có chồng lấn. Các kiểm tra tích hợp này bao phủ thay đổi dùng chung. Hồi quy ngoài Goal dùng artifact K27 cho hàm so nguồn trên host. Mức ổn định khi lặp job và hiệu quả nhận dạng trên các ảnh ngoài K28–K32 chưa được xác nhận. Các lượt chẩn đoán thay đổi cách cấp ảnh và bước đối soát, giữ cấu hình model của baseline. Kết quả đo vì vậy dùng để đánh giá luồng xử lý và chưa đủ để quy khác biệt cho model, nên Goal này giữ cấu hình routing và không dùng kết quả đối chứng model cũ.

### Lỗi nhận dạng tên để xử lý riêng

Theo yêu cầu cập nhật, lỗi chỉ ở trường tên được ghi lại để đối chiếu khi tối ưu nhận dạng tên. Điểm local vẫn tính theo rubric với hai ngoại lệ `nguoi_nop` ở phiếu `0319` và `0570` như mô tả trong `PUBLIC_TASKS.md`. Cả ba phiếu từng đọc sai tên trong bảng dưới có tên khớp ground truth ở lượt 0.47.0.

Đối chiếu thêm hai tên được miễn chấm trong CSV cuối. Phiếu `0319` ghi `Phạm Đình Mười`, còn ground truth ghi `Phạm Đinh Mười`. Phiếu `0570` ghi `Phạm Đình Mười`, khớp ground truth. Cả sáu tên được chấm của K30 đều khớp. Nếu tính cả hai trường được miễn, CSV cuối khớp 7/8 tên. [Điểm gộp 0.47.0](.harness-runs/local/documents-v047-combined/score.json)

| Task | Ảnh nguồn | Phiếu | Lỗi cần kiểm tra lại |
| --- | --- | --- | --- |
| `d4.hoa-don-viet-tay.s0102` | [IMG_20260210_1977.png](kit/tasks/public/d4.hoa-don-viet-tay.s0102/environment/files/phieu_thu/IMG_20260210_1977.png) | `0321` | `nguoi_nop` đọc chữ `Ngọc` thành `Nga`. Các trường còn lại của phiếu khớp ground truth trên 0.44.0. |
| `d4.hoa-don-viet-tay.s0100` | [IMG_20260120_4794.png](kit/tasks/public/d4.hoa-don-viet-tay.s0100/environment/files/phieu_thu/IMG_20260120_4794.png) | `0480` | Bản chép đầu đọc `Minh`. Bản chép vùng phóng to và CSV ở lượt xác minh đầu ghi `Ninh`. [Trajectory](.harness-runs/local/documents-v044-remaining/jobs/public/d4.hoa-don-viet-tay.s0100__kkU6H75/agent/trajectory.json) |
| `d4.hoa-don-viet-tay.s0104` | [IMG_20260426_8826.png](kit/tasks/public/d4.hoa-don-viet-tay.s0104/environment/files/phieu_thu/IMG_20260426_8826.png) | `0569` | Trên 0.46.0, CSV ghi `Lê Thị Ngà Anh` thay vì `Lê Thị Ngọc Anh`. Các trường khác khớp rubric. [Điểm lượt 0.46.0](.harness-runs/local/documents-v046-receipts/score.json) |

### Tái lập

Các lệnh chạy từ gốc repo bằng Python của Track 2 trong WSL. Cấu hình chấm điểm dùng V Swift mặc định, V Pro bổ trợ, ba model khả dụng qua gateway và tối đa 24 yêu cầu. Tham số `--agent-source` lấy đúng snapshot đã đo. Lệnh `local score` tổng hợp các trial đã chạy.

```bash
receipt=(--task d4.hoa-don-viet-tay.s0100)
remaining=(
  --task d4.tim-hoa-don.s0100 --task d4.tong-theo-cua-hang.s0104
  --task d4.tra-danh-sach.s0102
  --task d4.trich-cong-van.s0100 --task d4.trich-cong-van.s0101
  --task d4.hoa-don-viet-tay.s0102 --task d4.hoa-don-viet-tay.s0104
)
tasks=("${receipt[@]}" "${remaining[@]}")
baseline=.harness-runs/local/documents-v040-baseline/agent-src/personal_harness
agent=.harness-runs/local/documents-v047-receipt/agent-src/personal_harness
options=(--ak max_turns=24 --ak specialist_model=vnptai-hackathon-2026/v-pro)

python local_eval/track2 local run -n 2 --name documents-baseline-repro \
  --agent-source "$baseline" "${options[@]}" "${tasks[@]}"
python local_eval/track2 local run -n 1 --name documents-receipt-repro \
  --agent-source "$agent" "${options[@]}" "${receipt[@]}"
python local_eval/track2 local run -n 2 --name documents-remaining-repro \
  --agent-source "$agent" "${options[@]}" "${remaining[@]}"
python local_eval/track2 local score --latest-completed --name documents-score-repro \
  --job .harness-runs/local/documents-v047-receipt/jobs/public \
  --job .harness-runs/local/documents-v047-remaining/jobs/public "${tasks[@]}"

PYTHONPATH=src python -m unittest discover -s tests
python -m unittest discover -s local_eval
```

Tệp harness đã đổi gồm `src/personal_harness/minimal_harness.py`, `src/personal_harness/container_reader.py`, `src/personal_harness/file_tools.py` và `src/personal_harness/tool_runtime.py`. Bộ chấm gồm `local_eval/documents.py`, `local_eval/scoring.py` và `local_eval/track2`. Kiểm thử nằm ở `local_eval/test_documents.py`, `local_eval/test_cli.py`, `tests/test_agent_runtime.py`, `tests/test_approval_workflows.py` và `tests/test_document_reader.py`. Tài liệu cập nhật gồm `README.md`, `local_eval/README.md` và `EXPERIMENT.md`.

## 2026-12-26 · Xử lý bảng tính K23–K27

Phạm vi gồm 10 task, hai biến thể cho mỗi họ. Điểm đối chiếu workbook theo giá trị và kiểu ô, thứ tự dòng, vùng gộp và các sheet nguồn. Bảng lương được so theo mã nhân viên, yêu cầu ô tiền là số nguyên đã lưu và kiểm SHA-256 của tệp chấm công. Đối chiếu workbook tham chiếu với đầu vào xác nhận các thay đổi nằm trong vùng cho phép ở tám task cập nhật và tệp chấm công nguyên vẹn ở hai task lương. [Kiểm tra tệp tham chiếu](.harness-runs/local/spreadsheets-reference-final-rubric/score.json)

Bộ chấm chạy trên host. Kiểm thử dùng workbook đúng, sai, thiếu, công thức có giá trị đã lưu và thứ tự nhân viên tương đương. Lượt kiểm tra riêng với Docker và LibreOffice xác nhận công thức đúng được chấp nhận và công thức sai bị phát hiện ở đúng ô. Chấm lại một artifact cập nhật giá từ job đã có vẫn đạt 1. [Hồi quy bộ chấm](.harness-runs/local/spreadsheets-host-regression/score.json)

Baseline 0.37.0 đạt **7/10**. Job chạy với `-n 2`, V Swift khởi đầu, V Pro bổ trợ, cho phép chuyển giữa ba model của gateway và tối đa 24 yêu cầu mỗi task. Mã agent có SHA-256 `21ccfe69a84f635e7a72deb79ff8e646df9f084ab13e7009ff31071ca76c145c`. Job mất 27 phút 19 giây. Trung vị pha agent là 245,0 giây, pha dài nhất 530,3 giây. Có 157 yêu cầu, 3.408.067 token, 5 timeout, 0 lỗi 429 và tổng 1.195,7 giây chờ hạn mức qua các trial. [Job baseline](.harness-runs/local/spreadsheets-baseline/score.json) · [Baseline chấm lại](.harness-runs/local/spreadsheets-baseline-rescore/score.json)

| Task | Điểm 0.37.0 | Điểm 0.40.0 | Pha agent 0.37.0 (giây) | Pha agent 0.40.0 (giây) | Trial 0.40.0 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `d2.bang-cong-luong.s0100` | 0 | 1 | 83,3 | 154,5 | 1 |
| `d2.bang-cong-luong.s0101` | 1 | 1 | 528,2 | 496,7 | 1 |
| `d2.cong-theo-thang.s0100` | 0 | 1 | 528,6 | 339,0 | 2 |
| `d2.cong-theo-thang.s0101` | 1 | 1 | 231,3 | 213,5 | 1 |
| `d2.dien-gia-tri.s0100` | 1 | 1 | 222,4 | 144,1 | 1 |
| `d2.dien-gia-tri.s0101` | 1 | 1 | 258,7 | 62,6 | 1 |
| `d2.max-theo-nhom.s0100` | 1 | 1 | 530,3 | 449,1 | 2 |
| `d2.max-theo-nhom.s0101` | 0 | 1 | 528,2 | 391,9 | 1 |
| `d2.tach-thanh-dong.s0100` | 1 | 1 | 106,3 | 140,9 | 1 |
| `d2.tach-thanh-dong.s0101` | 1 | 1 | 42,4 | 114,8 | 2 |
| **Tỷ lệ đạt** | **70%** | **100%** | | | |

- Lương `s0100` thiếu tiền phạt đi muộn ở 9 nhân viên. Agent đọc vùng đầu của bảng rộng 38 cột rồi gán khoản này bằng 0. Tệp chấm công gốc vẫn khớp. [Trajectory](.harness-runs/local/spreadsheets-baseline/jobs/public/d2.bang-cong-luong.s0100__Fk48LKS/agent/trajectory.json)
- Cộng theo tháng `s0100` cộng nhầm một khoản ở C3. Agent phát hiện nhánh xử lý ghi chú sai và chạy các script thử trong `/tmp`. Workbook đã lưu vẫn chứa tổng cũ khi hết ngân sách pha agent. [Trajectory](.harness-runs/local/spreadsheets-baseline/jobs/public/d2.cong-theo-thang.s0100__yhQ6tfG/agent/trajectory.json)
- Cực đại theo nhóm `s0101` sai bốn ô ở cột đích. Agent dành những lượt cuối để kiểm các dòng điều chỉnh và sáp nhập. Workbook vẫn chọn sai dòng cực đại cho hai nhóm khi thời gian còn lại không đủ để gateway cấp yêu cầu mới. [Trajectory](.harness-runs/local/spreadsheets-baseline/jobs/public/d2.max-theo-nhom.s0101__YmY2siN/agent/trajectory.json)

0.38.0 đọc trước cấu trúc các workbook được nêu trong đề và PDF quy định ở luồng xuất XLSX. Tổng quan có tên sheet, kích thước, mẫu các dòng đầu và vị trí cột ngoài cùng. Prompt dành cho workbook yêu cầu đọc cụm ghi chú khác nhau trước khi phân loại, kiểm từng bước nối và tổng hợp, rồi chạy script qua `write_outputs` để lưu và mở lại tệp. Khi đối soát phát hiện lỗi, prompt yêu cầu sửa script chính và ghi lại workbook ngay. Ngân sách ký tự kết quả công cụ của luồng XLSX là 12.000. Kiểm thử harness qua 110 ca và kiểm thử bộ chấm qua 27 ca.

0.38.0 đạt **3/4** ở job chẩn đoán, gồm lương `s0101`, cộng theo tháng `s0100` và cực đại theo nhóm `s0101`. Job mất 15 phút 31 giây với `-n 2`. Có 81 yêu cầu, 1.900.484 token, 579,3 giây chờ hạn mức, 0 lỗi 429 và 3 timeout trên V Pro. Lương `s0100` đã tính đúng khấu trừ, nhưng còn sai tiền làm thêm của ba nhân viên. Script cuối đọc đúng cột ngày và dùng nhầm giá trị trả về của `date.weekday()` khi chọn hệ số cuối tuần. Tổng quan của phiên bản này cũng cắt chú giải khi workbook thiếu thông tin kích thước gốc. [Điểm 0.38.0](.harness-runs/local/spreadsheets-v038-diagnosis/score.json) · [Trajectory lương tháng 1](.harness-runs/local/spreadsheets-v038-diagnosis/jobs/public/d2.bang-cong-luong.s0100__6RQtn5c/agent/trajectory.json)

0.39.0 suy ra chiều rộng mẫu từ các dòng thực đọc khi workbook thiếu thông tin kích thước. Sheet chú giải hẹp giữ được đoạn mô tả dài hơn. Agent được nhắc lấy ngày từ tiêu đề, kiểm ngày thường và cuối tuần, dùng đúng quy tắc làm tròn và tạo workbook mới khi đầu ra chưa tồn tại. Tổng quan tự gom các giá trị văn bản khác nhau theo cột ghi chú hoặc trạng thái, kèm lần xuất hiện đầu và số dòng, để agent nhìn thấy cả các cụm phủ định trước khi viết bộ lọc. Kiểm tra trên đầu vào thật xác nhận hồ sơ văn bản chứa đủ 7–17 cụm ở sáu workbook có cột liên quan. Bộ kiểm thử đạt 112 ca harness và 27 ca bộ chấm.

Job lương 0.39.0 đạt **1/2**, chạy 6 phút 6 giây với `-n 2`, 33 yêu cầu, 764.380 token, 111,3 giây chờ hạn mức, 1 timeout và 0 lỗi 429. Lượt `s0101` giảm xuống 348,8 giây. Lượt `s0100` kết thúc trong 120,8 giây sau khi kiểm cấu trúc workbook, nhưng dùng một nhãn ngày duy nhất để lọc cả ngày lễ và ngày trong tuần, khiến ngày lễ trong tuần bị loại khỏi lương theo công. Script cũng bỏ hệ số thử việc ở hai dòng. [Điểm 0.39.0](.harness-runs/local/spreadsheets-v039-payroll/score.json) · [Trajectory](.harness-runs/local/spreadsheets-v039-payroll/jobs/public/d2.bang-cong-luong.s0100__KvpqZLR/agent/trajectory.json)

0.40.0 yêu cầu đối soát workbook bằng một lệnh thực thi khi đã có tệp đích. Lệnh kiểm lại một bản ghi chịu tác động của mỗi quy tắc, tách các thuộc tính có thể cùng đúng và so với giá trị đã lưu. Kiểm thử mock gateway xác nhận yêu cầu review chọn công cụ thực thi. Bộ kiểm thử harness đạt 113 ca.

Lượt lương `s0100` đạt 1 trên 0.40.0 với `-n 1`. Pha agent mất 154,5 giây. Agent đã ghi workbook đúng trước khi pha review gặp một timeout và hai lỗi máy chủ gateway. Bộ chấm sau đó đối chiếu đủ các dòng của workbook và xác nhận tệp chấm công gốc nguyên vẹn. Lượt này dùng 8 yêu cầu, 54.796 token gateway báo lại, 0 lỗi 429 và 0,005 giây chờ cấp hạn mức. [Điểm lương 0.40.0](.harness-runs/local/spreadsheets-v040-payroll/score.json)

Job chín task còn lại dùng đúng snapshot đó với `-n 2`. Điểm gộp lượt đầu là **7/10**, với 121 yêu cầu, 2.337.702 token, 4 timeout, 2 lỗi máy chủ gateway và 1 lỗi 429. Agent chờ lại 60 giây sau lỗi 429 ở task cộng theo tháng `s0101` và task đạt 1. Tổng thời gian chờ cấp hạn mức của 10 trial là 685,6 giây. [Điểm lượt đầu 0.40.0](.harness-runs/local/spreadsheets-v040-first-score/score.json)

- Cộng theo tháng `s0100` còn sai C3. Ghi chú của khoản chi bị cộng nhầm có trong 13 cụm văn bản đã đọc, nhưng bộ lọc dựa vào cụm cố định đã bỏ sót nghĩa của nó. Lệnh review đọc lại bảng đã lưu mà không kiểm khoản này. [Trajectory](.harness-runs/local/spreadsheets-v040-remaining/jobs/public/d2.cong-theo-thang.s0100__tUc4PVD/agent/trajectory.json)
- Cực đại theo nhóm `s0100` tính đúng tám dòng cực đại trong một lệnh đối soát muộn. Lệnh đó chỉ in giá trị. Artifact vẫn giữ sáu ô sai từ lần ghi trước. [Trajectory](.harness-runs/local/spreadsheets-v040-remaining/jobs/public/d2.max-theo-nhom.s0100__i5VZ7V7/agent/trajectory.json)
- Tách thành dòng `s0101` ghi đủ số dòng, nhưng đưa các dòng rỗng của nhân viên xuống cuối danh sách, làm sai thứ tự. [Trajectory](.harness-runs/local/spreadsheets-v040-remaining/jobs/public/d2.tach-thanh-dong.s0101__htUwngE/agent/trajectory.json)

### Xác nhận 10/10 trên 0.40.0

Chạy lại riêng ba task lỗi trong một job tuần tự. Cả ba đạt 1. Lượt cộng theo tháng sửa cách nhận diện khoản ứng chưa quyết toán và lưu lại tổng. Lượt cực đại sửa thứ tự so sánh tháng qua năm và ghi lại các ô cực đại. Lượt tách dòng ghi dòng trống của nhân viên ngay tại vị trí tương ứng. Cả ba job dùng cùng SHA-256 mã agent `0f137e9742f8ce26e97d20ed5a1acadfe1e82edbd462d78749b597e33fc2db2d`, cấu hình gateway và tùy chọn agent. Báo cáo gộp dùng `--latest-completed` và giữ 13 lượt, trong đó có ba lượt sai ban đầu. [Job chạy lại](.harness-runs/local/spreadsheets-v040-retry/score.json) · [Điểm cuối 10/10](.harness-runs/local/spreadsheets-v040-final/score.json)

Baseline chấm lại và báo cáo cuối dùng cùng SHA-256 manifest ground truth `69a0ad33dc15c41d64bec0cea94f45cfd93f3313d2d837a0946c6be7edb05a68`, bộ chấm `618c7979b529d89398e413068088df67b384fde1858f684c80a62174e8abb44a` và rubric XLSX `a61d4059e6f9321f47df78753665bd65971385b7ea1f8b773a345515269e930b`. Mỗi trial khớp checksum task tham chiếu và có manifest thu artifact, tệp đầu ra cùng trajectory riêng.

| Phạm vi đo | Trial | Yêu cầu | Token vào và ra | Timeout | 429 | Chờ hạn mức (giây) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 10 | 157 | 3.408.067 | 5 | 0 | 1.195,7 |
| 0.40.0 · các lượt dùng để chấm | 10 | 138 | 2.812.939 | 4 | 1 | 635,5 |
| 0.40.0 · mọi lượt kể cả ba lượt sai | 13 | 175 | 3.558.372 | 5 | 1 | 874,1 |

| Model | Yêu cầu baseline | Token baseline | Timeout baseline | Yêu cầu 0.40.0 | Token 0.40.0 | Timeout 0.40.0 | 429 ở 0.40.0 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V Flash | 56 | 1.411.167 | 2 | 59 | 1.483.423 | 1 | 0 |
| V Swift | 71 | 1.194.885 | 0 | 83 | 1.335.446 | 1 | 0 |
| V Pro | 30 | 802.015 | 3 | 33 | 739.503 | 3 | 1 |

Bảng theo model tính toàn bộ 13 lượt 0.40.0. Ba job lần lượt mất 3 phút 4 giây, 19 phút 13 giây và 16 phút 6 giây, với concurrency lần lượt 1, 2 và 1. Các lượt được chọn có trung vị pha agent 184,0 giây và pha dài nhất 496,7 giây. Pha dài nhất tính cả lượt sai là 530,1 giây. Ngoài timeout và 429, 0.40.0 ghi hai lỗi máy chủ và một lỗi kết nối. Bộ số liệu token lấy từ usage do gateway trả. Lịch sử một lượt ghi 429 với backoff 60 giây. Harness dùng timeout theo từng yêu cầu và kiểm thời gian còn lại trước khi thử lại trong ngân sách 600 giây.

Luồng mới áp dụng khi đề nêu workbook đầu vào và các tệp đích XLSX/XLSM, ở tác vụ tệp cục bộ. Bộ kiểm thử chung kiểm còn tương thích với nhánh desktop, web và JSON, đồng thời kiểm riêng cách đọc cột cuối, sheet thiếu kích thước, mẫu ghi chú và chọn công cụ đối soát sau khi lưu. Hồi quy bộ chấm dùng artifact cập nhật giá hiện có. Mức ổn định trên dữ liệu ngoài K23–K27 và tỷ lệ đạt khi chỉ chạy một lần vẫn chưa được xác minh bằng Harbor. Các lỗi quan sát được liên quan đến cấu trúc workbook, cách áp quy tắc và thời điểm ghi tệp. Cấu hình routing giữ nguyên, vì vậy không chạy hay dùng lại đối chứng pin từng model.

Tệp thay đổi gồm `src/personal_harness/container_reader.py`, `src/personal_harness/file_tools.py`, `src/personal_harness/minimal_harness.py`, `local_eval/spreadsheets.py`, `local_eval/scoring.py`, `local_eval/track2`, `local_eval/test_spreadsheets.py`, `local_eval/test_cli.py`, `tests/test_document_reader.py`, `tests/test_agent_runtime.py`, `README.md`, `local_eval/README.md` và `EXPERIMENT.md`.

Chạy từ gốc repo trong WSL bằng Python của Track 2 có các thư viện chấm XLSX. Dùng cấu hình đội với V Swift đứng đầu `VNPTAI_MODELS` và cả ba model được bật. Các lệnh `local run` tạo trial mới. Lệnh `local score` bên dưới chấm lại đúng các artifact đã xác nhận.

```bash
tasks=(
  --task d2.bang-cong-luong.s0100 --task d2.bang-cong-luong.s0101
  --task d2.cong-theo-thang.s0100 --task d2.cong-theo-thang.s0101
  --task d2.dien-gia-tri.s0100 --task d2.dien-gia-tri.s0101
  --task d2.max-theo-nhom.s0100 --task d2.max-theo-nhom.s0101
  --task d2.tach-thanh-dong.s0100 --task d2.tach-thanh-dong.s0101
)
python local_eval/track2 local run -n 2 --name spreadsheets-baseline-repro \
  --agent-source .harness-runs/local/spreadsheets-baseline/agent-src/personal_harness "${tasks[@]}"
python local_eval/track2 local score --name spreadsheets-baseline-rescore-repro \
  --job .harness-runs/local/spreadsheets-baseline/jobs/public "${tasks[@]}"

agent=.harness-runs/local/spreadsheets-v040-payroll/agent-src/personal_harness
options=(--ak max_turns=24 --ak specialist_model=vnptai-hackathon-2026/v-pro)
python local_eval/track2 local run -n 1 --name spreadsheets-v040-payroll-repro \
  --agent-source "$agent" "${options[@]}" --task d2.bang-cong-luong.s0100
python local_eval/track2 local run -n 2 --name spreadsheets-v040-remaining-repro \
  --agent-source "$agent" "${options[@]}" "${tasks[@]:2}"
python local_eval/track2 local run -n 1 --name spreadsheets-v040-retry-repro \
  --agent-source "$agent" "${options[@]}" \
  --task d2.cong-theo-thang.s0100 --task d2.max-theo-nhom.s0100 --task d2.tach-thanh-dong.s0101
python local_eval/track2 local score --latest-completed --name spreadsheets-v040-final-repro \
  --job .harness-runs/local/spreadsheets-v040-payroll/jobs/public \
  --job .harness-runs/local/spreadsheets-v040-remaining/jobs/public \
  --job .harness-runs/local/spreadsheets-v040-retry/jobs/public "${tasks[@]}"

PYTHONPATH=src python -m unittest discover -s tests
python -m unittest discover -s local_eval
```

## 2026-12-26 · Desktop ảo K10–K13

Baseline MinimalAgent 0.26.0 đạt **0/8**. Cả tám trial đã chấm từ artifact với `-n 2`, `max_turns=32`, V Swift do gateway cấp ban đầu và cho phép chuyển model theo hạn mức. Job mất 29 phút 47 giây, trung vị pha agent 350,1 giây, pha dài nhất 532,9 giây. SHA-256 mã agent là `53e861e7d9535a7e7375824d6f8febef945187638531d1a63021acf2f87b5dd8`. Báo cáo chấm lại nhận diện được cả hai tên thư mục K12 bị rút gọn. [Baseline score.json](.harness-runs/local/desktop-v026-baseline-rescore/score.json)

| Task | Điểm baseline | Pha agent baseline (giây) | Yêu cầu baseline | Điểm chẩn đoán 0.31.0 |
| --- | ---: | ---: | ---: | ---: |
| `d6.duyet-nghi-phep.s0100` | 0 | 387,7 | 32 | — |
| `d6.duyet-nghi-phep.s0102` | 0 | 532,9 | 28 | 0 |
| `d6.han-muc-cong-no.s0100` | 0 | 312,5 | 32 | — |
| `d6.han-muc-cong-no.s0113` | 0 | 530,7 | 28 | 0 |
| `d5.cap-nhat-thong-tin-khach.s0100` | 0 | 281,0 | 32 | — |
| `d5.cap-nhat-thong-tin-khach.s0102` | 0 | 397,4 | 32 | 0 |
| `d5.chon-nha-cung-cap.s0101` | 0 | 262,6 | 32 | 0 |
| `d5.chon-nha-cung-cap.s0103` | 0 | 197,4 | 32 | — |

| Model ở baseline | Yêu cầu | Token vào và ra | Timeout |
| --- | ---: | ---: | ---: |
| V Flash | 103 | 1.384.715 | 1 |
| V Swift | 100 | 1.106.688 | 5 |
| V Pro | 45 | 598.942 | 5 |

Baseline có 2 lỗi 429 và tổng 1.032,5 giây chờ cấp hạn mức, gồm các khoảng chờ đồng thời. K12 và K13 chỉ khai báo URL gốc và tệp token, khiến 0.26.0 bỏ qua công cụ desktop và không lưu được thay đổi. K10 có lỗi thiếu tọa độ, lệnh `wait` chưa hỗ trợ và HTTP 400 khi dùng `minus`. K11 `s0100` gọi 20 lượt `run_shell` và không lưu quyết định. K11 `s0113` gặp 6 timeout, với ước tính đầu vào và đầu ra khoảng 27.512–33.423 token cho các yêu cầu bị timeout. [K12](.harness-runs/local/desktop-v026-baseline/jobs/public/d5.cap-nhat-thong-tin-khach.s010__JM5JNrn/agent/trajectory.json) · [K10](.harness-runs/local/desktop-v026-baseline/jobs/public/d6.duyet-nghi-phep.s0102__W4qbhWk/agent/trajectory.json) · [K11](.harness-runs/local/desktop-v026-baseline/jobs/public/d6.han-muc-cong-no.s0113__ZLdFh2K/agent/trajectory.json)

0.27.0 nhận diện mô tả desktop có URL gốc và token, giữ ảnh để đọc lại trong container, hỗ trợ lô đến 12 thao tác có chờ và chuẩn hóa phím, trả tọa độ OCR cho ảnh cắt và giảm ngữ cảnh hình ảnh đã cũ. Prompt yêu cầu kiểm chứng bản ghi, đọc lại trạng thái và ghi báo cáo sớm. Nhánh gọi gateway, lựa chọn model và giới hạn 600 giây giữ theo cấu hình baseline.

Lượt chẩn đoán 0.27.0 với một biến thể mỗi nhóm đạt **0/4**, chạy `-n 2`, `max_turns=32` trong 14 phút 6 giây. K12 `s0102` có JSON đúng, hai thư và hai lượt đóng yêu cầu còn thiếu. K13 `s0101` ở lại màn hình PDF nhiều lượt. K11 `s0113` mở các đơn đã giao từ danh sách chung trong khi giao diện có liên kết tới hàng đợi duyệt. K10 `s0102` dùng nhiều lệnh shell cho từng thao tác và chưa ghi báo cáo. Tổng 128 yêu cầu, 1.756.641 token, 1 timeout V Pro, 0 lỗi 429 và 342,7 giây chờ cấp hạn mức. [Điểm chẩn đoán](.harness-runs/local/desktop-v027-diagnosis/score.json) · [K12](.harness-runs/local/desktop-v027-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__qnWJQSY/agent/trajectory.json) · [K11](.harness-runs/local/desktop-v027-diagnosis/jobs/public/d6.han-muc-cong-no.s0113__P6ymEhN/agent/trajectory.json)

0.28.0 thêm thao tác quay lại và bấm theo nhãn OCR duy nhất, phát hiện màn hình giữ nguyên sau thao tác và ngăn phát lại cùng lô trên màn hình đó. Agent chọn công cụ desktop ở lượt đầu, ưu tiên hàng đợi hoặc bộ lọc phù hợp với đề và xử lý sớm từng bản ghi độc lập đã xác minh. Kiểm thử cục bộ đạt 72 ca harness và 21 ca bộ chấm. Các ca mới mô phỏng giao thức desktop HTTP, tọa độ OCR sau cắt ảnh, lần bấm lặp trong vòng gọi model và tên trial Harbor bị cắt.

Ba lượt đối chứng `d5.chon-nha-cung-cap.s0101` dùng 0.28.0 cùng SHA-256 `cb67ac1c2459d1c277ff99e36610f5d484a0bdc5598525ed1383bc5a80dfeb83`, `-n 1`, `max_turns=32` và pin model riêng từng lượt. Các lượt dùng cùng bộ chấm và ground truth.

| Model | Điểm | Pha agent (giây) | Yêu cầu | Token vào và ra | Chờ hạn mức (giây) | 429 | Timeout |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [V Flash](.harness-runs/local/desktop-v028-matrix-v-flash/score.json) | 0 | 350,2 | 32 | 296.430 | 88,5 | 0 | 0 |
| [V Swift](.harness-runs/local/desktop-v028-matrix-v-swift/score.json) | 0 | 528,4 | 30 | 435.495 | 373,7 | 0 | 0 |
| [V Pro](.harness-runs/local/desktop-v028-matrix-v-pro/score.json) | 0 | 525,5 | 25 | 327.642 | 314,9 | 0 | 0 |

Container của V Flash không cài được OCR dù cùng cấu hình mã. V Swift và V Pro mở được thư và tài liệu, sau đó hết ngân sách chờ cấp hạn mức khi còn thiếu thư gửi và báo cáo. Kết quả chưa xác nhận model nào cải thiện điểm. Giữ cách chọn model mặc định để đánh giá các sửa đổi giao diện ở 0.29.0.

0.29.0 chuẩn bị OCR tiếng Anh trước, sau đó nạp tiếng Việt trong thời gian còn lại. Lệnh bấm theo nhãn chấp nhận một lỗi ký tự OCR cho cụm chữ dài khi có đúng một vị trí và giữ nguyên đối chiếu chính xác với chuỗi chứa chữ số. Agent có thể chụp hai ảnh giữa lô và xem lại ảnh gốc sau đó. Với đề chỉ có dịch vụ desktop và đầu ra JSON, agent dùng công cụ desktop, lưu bản chép từ ảnh và ghi bằng `build_json`. Lượt thao tác thông thường đặt tối đa 4.096 token, dựa trên số token đầu ra quan sát được ở 0.27.0 và 0.28.0. Lượt phục hồi sau khi phản hồi bị cắt có thể dùng giới hạn 8.192. Kiểm thử đạt 75 ca harness và 21 ca bộ chấm, gồm ảnh giữa lô, giữ lại ảnh khi thao tác lỗi, sửa một ký tự OCR và định tuyến công cụ cho quy trình desktop có báo cáo JSON.

0.29.0 đạt **0/4** với `-n 2` và `max_turns=32`. Bốn lượt có thao tác desktop và tệp JSON. K12 `s0102` ghi đúng báo cáo, còn trạng thái ứng dụng thiếu các thay đổi. K13 `s0101` đúng nhà cung cấp và tổng giá trị, nhưng thêm một báo giá hợp lệ vào `bi_loai` và chưa gửi thư. K10 và K11 thiếu quyết định đã lưu. Job mất 16 phút 3 giây, dùng 128 yêu cầu và 2.103.290 token, có 6 timeout, 0 lỗi 429 và 597,3 giây chờ hạn mức. [Điểm 0.29.0](.harness-runs/local/desktop-v029-diagnosis/score.json)

0.30.0 giữ lại đường dẫn và nhãn tiêu đề của các ảnh desktop cũ để rút nhỏ ngữ cảnh, đồng thời loại lượt chụp trùng ở cuối lô. Công cụ trả các vị trí khớp khi nhãn trùng, cho giới hạn vùng tìm và chọn tab đã thấy theo số thứ tự. Các cụm được nhấn mạnh trong đề được đối chiếu với nhãn OCR đang hiển thị. Lượt chẩn đoán thử `max_turns=44` vì cả bốn trial 0.29.0 dừng ở mốc 32 trong khi pha agent vẫn dưới 600 giây. Khi tiến trình Harbor ngừng, K12 `s0102` và K13 `s0101` đã chấm ở 0 sau 409,0 và 357,1 giây. Hai trial K10 và K11 thiếu `result.json`. [Điểm chấm lại 0.30.0](.harness-runs/local/desktop-v030-diagnosis-rescore/score.json)

0.31.0 xác thực tọa độ theo kích thước ảnh, giữ tối đa ba ảnh giữa lô, đọc OCR phần thân khi trình duyệt mở PDF và giữ những kết quả đọc quy chế gần nhất trong ngữ cảnh. 0.32.0 giữ nguyên kích thước ảnh toàn màn hình để tọa độ trùng với ảnh, đưa thêm nhãn ở giữa khung hình vào kết quả OCR, hỗ trợ tìm chữ bằng Chromium và điền các ô liên tiếp theo thứ tự Tab. Kiểm thử cục bộ đạt 80 ca harness và 21 ca bộ chấm. Các ca mới kiểm tra chuỗi phím tìm và điền, giữ tiếng Việt và xuống dòng, từ chối bấm ngoài màn hình và giới hạn vùng điều khiển khi OCR trả nhiều vị trí.

0.31.0 đạt **0/4** trong 13 phút 55 giây với `-n 2` và `max_turns=44`. Bốn trial dùng đủ 44 yêu cầu, tổng 1.997.504 token và 368,5 giây chờ cấp hạn mức. Hai timeout đều trên V Flash, tổng lỗi 429 bằng 0. K12 `s0102` ghi đúng JSON. Snapshot của lượt này thiếu cả hai thư và hai lần đóng yêu cầu. K13 `s0101` trích được quy chế từ ảnh PDF nhưng bỏ sót báo giá và chưa gửi thư. [Điểm 0.31.0](.harness-runs/local/desktop-v031-diagnosis/score.json) · [K12](.harness-runs/local/desktop-v031-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__RL9nhxV/agent/trajectory.json) · [K13](.harness-runs/local/desktop-v031-diagnosis/jobs/public/d5.chon-nha-cung-cap.s0101__ArCPVFh/agent/trajectory.json)

0.32.0 đạt **0/4** trong 14 phút 16 giây với cùng bốn biến thể, `-n 2` và `max_turns=44`. Job dùng 176 yêu cầu, 1.972.494 token, 322,0 giây chờ, hai timeout và 0 lỗi 429. K12 vẫn ghi đúng JSON. K10 bấm nhiều lần vào tiêu đề bảng dù hàng đúng phòng ban đã có sẵn. K13 gặp lỗi tìm mã thư sau khi thu trình duyệt, trong khi OCR đọc đúng các mã đó ở mức phóng mặc định. [Điểm 0.32.0](.harness-runs/local/desktop-v032-diagnosis/score.json) · [K10](.harness-runs/local/desktop-v032-diagnosis/jobs/public/d6.duyet-nghi-phep.s0102__3p6iazS/agent/trajectory.json) · [K13](.harness-runs/local/desktop-v032-diagnosis/jobs/public/d5.chon-nha-cung-cap.s0101__bUL7VQB/agent/trajectory.json)

0.33.0 thêm `visit_links` để mở nhiều mục đã quan sát từ cùng một danh sách, chụp từng mục rồi kiểm lại nhãn danh sách trước khi mở mục tiếp theo. Khi OCR khó đọc nhãn, công cụ thử phóng to vùng tìm. Agent thấy các ô cùng hàng với nhãn khớp phạm vi đề và giữ kết quả đọc quy chế khi quay lại PDF. Lượt chẩn đoán có thể bật `desktop_trace_frames=true` để lưu một số ảnh vào thư mục log agent và đối chiếu trực quan với tọa độ trong trajectory. Kiểm thử cục bộ đạt 87 ca harness và 21 ca bộ chấm.

0.34.0 đưa thao tác đọc nhiều liên kết ra công cụ `inspect_visible_links` và nhận diện chữ gạch chân màu từ điểm ảnh bên trong khung OCR. Thử trực tiếp trên ảnh đầu lượt K13 xác nhận nhận diện được liên kết mã thư và loại được tiêu đề tĩnh. Ảnh thật cũng xác nhận hai kiểu bố cục cần hướng dẫn thêm cho agent. K12 cho chỉnh trạng thái ngay ở bảng rồi bấm Lưu. K13 có form soạn nằm dưới danh sách thư. Kiểm thử cục bộ đạt 88 ca harness và 21 ca bộ chấm. [Bảng trạng thái K12](.harness-runs/local/desktop-v033-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__HfHrNV6/agent/desktop-008-01-01.png) · [Hộp thư K13](.harness-runs/local/desktop-v033-diagnosis/jobs/public/d5.chon-nha-cung-cap.s0101__UBT3jXo/agent/desktop-initial.png)

0.34.0 đạt **0/4** với `-n 2` và `max_turns=56`. Job mất 18 phút 27 giây, dùng 224 yêu cầu, 2.797.765 token và 795,4 giây chờ cấp hạn mức. Có một lỗi kết nối API, 0 timeout và 0 lỗi 429. K10 `s0102` ghi đúng JSON và lưu một quyết định. Snapshot thiếu quyết định còn lại và phần cập nhật quỹ phép tương ứng. K12 `s0102` ghi đúng JSON và lưu hai thư với mã lý do sai khác mẫu. [Điểm 0.34.0](.harness-runs/local/desktop-v034-diagnosis/score.json)

Ở 0.34.0, lệnh điền theo lô trên K12 `s0102` bấm trúng cột nhãn, khiến các lần Tab sau đó nhập lệch trường. 0.35.0 dùng viền và nền ô trong ảnh mới để đưa điểm bấm gần nhãn vào ô trên cùng hàng. Kiểm tra trên ảnh của trial xác nhận điểm bấm được dịch vào trường người nhận. Bản này cũng giữ bảng theo dõi theo mã qua các lượt model và gợi ý liên kết đang thấy khi nhiều lần bấm chưa chuyển trang. [Ảnh biểu mẫu sau lần điền lệch](.harness-runs/local/desktop-v034-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__NwWsvfm/agent/desktop-028-01-01.png)

K12 `s0102` đã lưu hai thư đúng người nhận và mã thư gốc ở 0.34.0, nhưng dùng `Không` thay cho mã `KHONG` và chưa đóng hai phiếu. 0.35.0 đọc danh sách mã được khai báo trong dòng mẫu của đề và báo lỗi trước khi nhập nếu nội dung dùng mã ngoài danh sách. Ở K11 `s0113`, agent đã đóng tab ban đầu trong khi PDF vẫn mở. Công cụ mới có thể mở lại trang làm việc nếu hai lần OCR thanh địa chỉ ban đầu cho cùng URL nội bộ hợp lệ. Bộ nhận diện liên kết cũng giữ nhãn điều hướng đầu trang và hỗ trợ nét gạch chân đứt đoạn. Kiểm tra ảnh thật đã nhận diện được hai liên kết điều hướng ở K11. Kiểm thử cục bộ đạt 97 ca harness và 21 ca bộ chấm. [Trial K12](.harness-runs/local/desktop-v034-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__NwWsvfm/) · [Màn hình ban đầu K11](.harness-runs/local/desktop-v034-diagnosis/jobs/public/d6.han-muc-cong-no.s0113__nLtAgqA/agent/desktop-initial.png)

Trong 0.35.0, K12 `s0102` lưu đúng hai lượt đóng phiếu. Bộ chấm ghi 0 vì thiếu cả hai thư gửi và JSON. Trajectory cho thấy công cụ chọn mã từ chú thích toàn trang hai lần. Phím chọn theo ký tự trong menu và nút lưu có số lượng thay đổi đã cập nhật đúng trạng thái trước khi pha agent dừng vì hạn mức. K13 `s0101` đọc nhiều thư trong một lô, nhưng ghi chép quy chế dài 514 ký tự bị từ chối và một lần bấm thanh tác vụ thu nhỏ trình duyệt. Yêu cầu cuối gặp timeout nên trial K13 có trạng thái `run_error`. [Trajectory K12](.harness-runs/local/desktop-v035-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__dgxvUUq/agent/trajectory.json) · [Ảnh trình duyệt thu nhỏ K13](.harness-runs/local/desktop-v035-diagnosis/jobs/public/d5.chon-nha-cung-cap.s0101__bgXbD72/agent/desktop-028-01-01.png)

0.35.0 hoàn tất trong 18 phút 57 giây với `-n 2` và `max_turns=56`. Hai trial có điểm 0 và hai trial không có điểm vì timeout ở yêu cầu cuối. K10 `s0102` cũng thu nhỏ trình duyệt sau khi bấm trên thanh tác vụ, rồi kết thúc khi chưa lưu quyết định hoặc JSON. K11 `s0113` gọi sai trường `values` cho mã chọn và nhiều lần bấm nhãn cạnh ô chọn. Cả job dùng 209 yêu cầu, 2.885.280 token, 704,9 giây chờ hạn mức, 3 timeout và 0 lỗi 429. Hai timeout trên V Swift và một trên V Flash. [Điểm 0.35.0](.harness-runs/local/desktop-v035-diagnosis/score.json) · [K10](.harness-runs/local/desktop-v035-diagnosis/jobs/public/d6.duyet-nghi-phep.s0102__HXXmYEq/agent/trajectory.json) · [K11](.harness-runs/local/desktop-v035-diagnosis/jobs/public/d6.han-muc-cong-no.s0113__a8XPvsY/agent/trajectory.json)

0.36.0 giới hạn tìm lựa chọn quanh ô đang mở, thêm bấm riêng liên kết gạch chân, nhận diện thanh tác vụ và kiểm tra cửa sổ trình duyệt trước khi đưa địa chỉ ban đầu vào thanh địa chỉ. Bảng theo dõi giữ tối đa 900 ký tự dữ kiện mỗi mục và trả lỗi kèm tên trường cùng giới hạn. Khi gateway hết số lượt thử sau khi đã thấy desktop, agent vẫn trả trajectory và để Harbor thu trạng thái lưu. OCR xác nhận đúng URL trên bốn ảnh ban đầu và từ chối ảnh đã thu nhỏ trình duyệt. Thử điểm ảnh nhận đúng ranh giới thanh tác vụ trên ba ảnh thật và dịch điểm bấm K11 từ nhãn x=303 vào ô chọn x=334 trên cùng hàng. Kiểm thử đạt 105 ca harness và 21 ca bộ chấm, gồm mã trùng ở chú thích, nhãn trùng menu, khôi phục trình duyệt và thu trạng thái sau timeout. [Ảnh đầu lượt K11](.harness-runs/local/desktop-v035-diagnosis/jobs/public/d6.han-muc-cong-no.s0113__a8XPvsY/agent/desktop-initial.png)

Trajectory 0.36.0 xác nhận công cụ đọc được địa chỉ ban đầu ở K12 và K13 và lưu được ghi chép quy chế 515 ký tự. Agent vẫn mở lại các thư có dữ kiện đã xuất hiện trong OCR. 0.37.0 giữ nhãn liên kết, đường dẫn và OCR của từng ảnh giữa lô trong ngân sách ngữ cảnh hiện có. Khi OCR bỏ sót tiêu đề danh sách sau khi quay về, công cụ tìm lại liên kết vừa mở gần vị trí ban đầu để xác nhận. Các trường ghi chép tùy chọn để trống được bỏ qua, giúp giữ dữ kiện của các mục còn lại. Runner local nhận `--agent-source` để tái lập từ gói mã đã lưu. [K12](.harness-runs/local/desktop-v036-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__eG4hmca/agent/trajectory.json) · [K13](.harness-runs/local/desktop-v036-diagnosis/jobs/public/d5.chon-nha-cung-cap.s0101__fEgY3rj/agent/trajectory.json)

Các báo cáo từ baseline chấm lại đến 0.35.0 đối chiếu cùng SHA-256 manifest ground truth `69a0ad33dc15c41d64bec0cea94f45cfd93f3313d2d837a0946c6be7edb05a68`, bộ chấm `ac8f7ae9fb4709389d3507bf615a39274a58e6e4ae380644e59ea06ba02c9ec7` và quy tắc desktop `a0fe459fb402c4ecccf217db8815d70e645e34d1525a20c0591b0f0a83c6f514`.

Tại mốc đóng gói, 0.36.0 đạt 0/4 và 0.37.0 đạt 0/2. Lượt 0.37.0 chạy tuần tự với `-n 1`, `max_turns=56` và `desktop_trace_frames=true`. Hai trial dùng 112 yêu cầu, chờ hạn mức tổng cộng 7,3 giây và gặp một timeout. Pha agent của K12 `s0102` mất 344,5 giây, K13 `s0101` mất 403,2 giây. Chưa có kết quả đủ tám task trên cùng bản mã. [Điểm 0.36.0](.harness-runs/local/desktop-v036-diagnosis/score.json) · [Điểm 0.37.0](.harness-runs/local/desktop-v037-mail-diagnosis/score.json)

Từ gốc repo trong WSL dùng Python của Track 2. `--agent-source` chọn gói mã đã lưu, còn `local score` chấm lại artifact đã thu. Cả hai lệnh chọn cùng tám task.

```bash
tasks=(
  --task d6.duyet-nghi-phep.s0100 --task d6.duyet-nghi-phep.s0102
  --task d6.han-muc-cong-no.s0100 --task d6.han-muc-cong-no.s0113
  --task d5.cap-nhat-thong-tin-khach.s0100 --task d5.cap-nhat-thong-tin-khach.s0102
  --task d5.chon-nha-cung-cap.s0101 --task d5.chon-nha-cung-cap.s0103
)
python local_eval/track2 local run -n 2 --ak max_turns=32 --name desktop-baseline-repro \
  --agent-source .harness-runs/local/desktop-v026-baseline/agent-src/personal_harness "${tasks[@]}"
python local_eval/track2 local score --job .harness-runs/local/desktop-v026-baseline/jobs/public \
  --name desktop-baseline-rescore-repro "${tasks[@]}"
```

Với mã nguồn 0.28.0, lặp đối chứng từng model.

```bash
for model in v-flash v-swift v-pro; do
  python local_eval/track2 local run -n 1 --ak max_turns=32 --model "$model" \
    --agent-source .harness-runs/local/desktop-v028-matrix-v-swift/agent-src/personal_harness \
    --task d5.chon-nha-cung-cap.s0101 --name "desktop-matrix-$model-repro"
done
```

Lượt chẩn đoán 0.31.0 dùng một biến thể mỗi nhóm và giới hạn 44 yêu cầu.

```bash
python local_eval/track2 local run -n 2 --ak max_turns=44 --name desktop-v031-diagnosis-repro \
  --agent-source .harness-runs/local/desktop-v031-diagnosis/agent-src/personal_harness \
  --task d6.duyet-nghi-phep.s0102 --task d6.han-muc-cong-no.s0113 \
  --task d5.cap-nhat-thong-tin-khach.s0102 --task d5.chon-nha-cung-cap.s0101
```

Lượt chẩn đoán từ 0.34.0 dùng bốn biến thể với log ảnh và 56 lượt model tối đa. Để tái lập 0.36.0, dùng mã nguồn lưu cùng lượt chạy.

```bash
python local_eval/track2 local run -n 2 --ak max_turns=56 --ak desktop_trace_frames=true \
  --name desktop-v036-diagnosis-repro \
  --agent-source .harness-runs/local/desktop-v036-diagnosis/agent-src/personal_harness \
  --task d6.duyet-nghi-phep.s0102 --task d6.han-muc-cong-no.s0113 \
  --task d5.cap-nhat-thong-tin-khach.s0102 --task d5.chon-nha-cung-cap.s0101
```

## 2026-12-26 · Baseline nhóm Duyệt chi và thanh toán

MinimalAgent 0.24.0 đạt **5/15 task** ở nhóm `payments`. Job chấm đủ 15 task với `-n 2` và `max_turns=32`. Mã agent có SHA-256 `8518373ca81e302e93d44afba3b56d169cc0efd30ad4ac9b4852b0dd9575494b`, trùng bản nhóm `inventory` đạt **16/16**. Bộ chấm cập nhật xác nhận lại cả 16 artifact đã đạt điểm của nhóm `inventory`. [Baseline nhóm 2](.harness-runs/local/payments-v024-baseline-verified/score.json) · [Baseline nhóm 1 chấm lại](.harness-runs/local/inventory-v024-baseline-rubric-final/score.json)

| Task | Điểm baseline | Pha agent (giây) |
| --- | ---: | ---: |
| `d1.duyet-phieu-chi-gui.s0104` | 0 | 195,1 |
| `d1.duyet-phieu-chi-gui.s0105` | 0 | 250,0 |
| `d1.duyet-phieu-chi-gui.s0116` | 0 | 228,4 |
| `d2.duyet-chi-quy.s0100` | 0 | 277,3 |
| `d2.duyet-chi-quy.s0101` | 0 | 459,9 |
| `d2.duyet-thanh-toan-ncc.s0100` | 1 | 87,7 |
| `d2.duyet-thanh-toan-ncc.s0101` | 1 | 99,7 |
| `d2.duyet-thanh-toan-ncc.s0102` | 1 | 124,4 |
| `d5.doi-chieu-ba-ben.s0100` | 0 | 533,2 |
| `d5.doi-chieu-ba-ben.s0101` | 0 | 534,0 |
| `d5.doi-chieu-ba-ben.s0102` | 0 | 531,6 |
| `d6.cong-tac-phi.s0100` | 1 | 299,3 |
| `d6.cong-tac-phi.s0101` | 1 | 218,0 |
| `d6.cong-tac-phi.s0102` | 0 | 318,1 |
| `d6.cong-tac-phi.s0103` | 0 | 339,2 |

Job mất 42 phút 44 giây. Trung vị pha agent là 277,3 giây, pha dài nhất là 534,0 giây. Cửa sổ 60 giây theo thời điểm cấp hạn mức đạt đỉnh 20 yêu cầu và 162.028 token được gateway báo lại. Tổng thời gian chờ hạn mức của các trial là 2.200,5 giây, gồm các khoảng chờ đồng thời.

| Model trong luồng hỗn hợp | Yêu cầu | Token đầu vào và đầu ra | Timeout yêu cầu | Lỗi 429 |
| --- | ---: | ---: | ---: | ---: |
| V Flash | 157 | 2.399.676 | 3 | 0 |
| V Swift | 131 | 1.829.129 | 3 | 0 |
| V Pro | 82 | 1.313.137 | 0 | 0 |

- Cả ba lượt desktop từ xa dùng hết 32 yêu cầu khi vẫn thiếu quyết định và báo cáo. Trajectory ghi nhiều lần gọi sai trường JSON của dịch vụ desktop. [Trajectory s0104](.harness-runs/local/payments-v024-baseline/jobs/public/d1.duyet-phieu-chi-gui.s0104__maHN4LK/agent/trajectory.json)
- X11 `s0101` tạo báo cáo và lưu hai trong năm quyết định. Bản ghi số tiền đã duyệt và mã lý do trên ứng dụng được kiểm riêng với báo cáo. [Trajectory s0101](.harness-runs/local/payments-v024-baseline/jobs/public/d2.duyet-chi-quy.s0101__pGZYLaQ/agent/trajectory.json)
- Ba lượt đối chiếu ba bên chưa lưu phê duyệt. `s0101` sinh thêm tám ảnh khi chạy lệnh chuyển PDF trong cây thư mục nguồn. [Trajectory s0101](.harness-runs/local/payments-v024-baseline/jobs/public/d5.doi-chieu-ba-ben.s0101__A5bLzQE/agent/trajectory.json)
- Công tác phí `s0102` có báo cáo đúng nhưng một số tiền trong ứng dụng cao hơn tham chiếu 50.000 đồng. Bộ chấm xác nhận JSON đạt và trạng thái ứng dụng sai. [Trajectory s0102](.harness-runs/local/payments-v024-baseline/jobs/public/d6.cong-tac-phi.s0102__U3gRucL/agent/trajectory.json)

### Đối chứng trên 0.25.0

Lượt năm task dùng hai trial đồng thời và tối đa 32 yêu cầu. Thay đổi gồm công cụ thao tác và chụp màn hình, xem một trang PDF qua tệp tạm và nhận diện quyết định duyệt trên dịch vụ có phiên đăng nhập. [Kết quả](.harness-runs/local/payments-v025-diagnosis/score.json)

| Task | 0.24.0 | 0.25.0 | Pha agent 0.25.0 (giây) |
| --- | ---: | ---: | ---: |
| `d1.duyet-phieu-chi-gui.s0104` | 0 | 0 | 275,0 |
| `d2.duyet-chi-quy.s0101` | 0 | 0 | 388,2 |
| `d4.doi-chieu-nhap-kho.s0100` | 1 | 1 | 114,3 |
| `d5.doi-chieu-ba-ben.s0101` | 0 | 0 | 530,8 |
| `d6.cong-tac-phi.s0102` | 0 | 1 | 516,3 |

Ở công tác phí `s0102`, hai khoản được duyệt đã được đọc lại với đúng số tiền 5.100.000 và 5.850.000 đồng. Ở duyệt chi quỹ `s0101`, cả năm quyết định đã lưu và báo cáo đúng. Ba mã từ chối bị lưu theo lựa chọn cũ của menu. Công cụ desktop từ xa gửi đúng cấu trúc thao tác nhưng chưa có nhãn OCR, và trial hết lượt khi dò tọa độ. [Trajectory công tác phí](.harness-runs/local/payments-v025-diagnosis/jobs/public/d6.cong-tac-phi.s0102__GWYtnWE/agent/trajectory.json) · [Trajectory duyệt chi quỹ](.harness-runs/local/payments-v025-diagnosis/jobs/public/d2.duyet-chi-quy.s0101__xuaDJeH/agent/trajectory.json)

Trong lượt đối chiếu ba bên, một yêu cầu giữ 46.355 ký tự kết quả công cụ do ba phản hồi mới nhất được giữ nguyên. Agent phải chờ hạn mức 49,1 giây trước lượt ghi báo cáo và hết ngân sách gateway trước lượt kiểm tra tiếp theo. 0.26.0 có thể rút gọn cả phản hồi mới quá dài, giữ đường dẫn tệp đã lưu và duy trì cặp lời gọi với phản hồi. Bản này cũng thử chuẩn bị OCR khi mở desktop từ xa và yêu cầu đọc lại giá trị đã chọn trước khi lưu quyết định. [Trajectory đối chiếu](.harness-runs/local/payments-v025-diagnosis/jobs/public/d5.doi-chieu-ba-ben.s0101__hNGDYsU/agent/trajectory.json)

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
