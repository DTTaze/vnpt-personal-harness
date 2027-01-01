# Chấm local task public

Chạy từ gốc repo bằng Python của môi trường Track 2. Trên Windows, chạy trong WSL có Docker và starter kit đã cài. Lệnh lấy cấu hình gateway từ `kit/.env.team` theo mặc định.

```bash
python local_eval/track2 local run --group inventory --name inventory-final
python local_eval/track2 local run --group payments --ak max_turns=32 -n 2 --name payments-baseline
python local_eval/track2 local run --group desktop --ak max_turns=32 -n 2 --name desktop-baseline
python local_eval/track2 local run --group x11 -n 2 --name x11-baseline
python local_eval/track2 local run --group web -n 2 --name web-baseline
python local_eval/track2 local run --group spreadsheets -n 2 --name spreadsheets-check
python local_eval/track2 local run --group documents -n 2 --name documents-check
python local_eval/track2 local run --group operations -n 2 --name operations-check
python local_eval/track2 local run --group operations --single-pass -n 2 --name operations-single
python local_eval/track2 local run --group all --ak max_turns=32 -n 2 --name public-final
python local_eval/track2 local run --task d1.cap-nhat-gia-hang-loat.s0100 --name price-check
python local_eval/track2 local score --group inventory \
  --job .harness-runs/local/inventory-final/jobs/public --name inventory-rescore
```

Có thể dùng `track2 local …` trực tiếp trong shell hiện tại bằng hàm sau. Các lệnh khác, gồm `run`, `batch`, `doctor` và `submit`, được chuyển nguyên tham số đến CLI của starter kit.

```bash
TRACK2_LOCAL="$PWD/local_eval/track2"
track2() { python "$TRACK2_LOCAL" "$@"; }
```

`local run` mặc định chạy hai task đồng thời trong Harbor, tối đa 24 yêu cầu model mỗi task và có V Pro bổ trợ. Dùng `-n 1` để chạy tuần tự khi đối chiếu hạn mức gateway. Harness chọn model theo dạng nhiệm vụ từ `VNPTAI_MODELS`. Dùng `--model v-flash`, `--model v-swift` hoặc `--model v-pro` để thử nghiệm một model duy nhất. Có thể dùng `--kit`, `--env-file` và `--ak K=V`. Khi truyền `--ak`, hãy truyền cả các tùy chọn agent cần giữ cho lần chạy đó.

`--single-pass` chạy một trial cho mỗi task và đặt `--max-retries 0` khi gọi Harbor qua callback của Track 2. Đọc trực tiếp `score.json` của job mới. Tùy chọn này không thay đổi cơ chế xử lý lỗi request trong một trial của agent.

Từ 0.66.0, để tắt cả việc gửi lại request gateway, đặt `gateway_retries=0` (mặc định 2). SDK OpenAI đã tắt retry riêng. Khi dùng `--ak`, giữ đủ các tùy chọn cần thiết như trong lệnh dưới đây. Dùng tên job mới cho mỗi phép đo độc lập.

```sh
python local_eval/track2 local run --group operations --single-pass -n 2 --ak max_turns=24 --ak specialist_model=vnptai-hackathon-2026/v-pro --ak gateway_retries=0 --name operations-no-retries
```

Nhóm `operations` gồm 17 task K33–K37. Dùng `--agent-source` trỏ đến thư mục `personal_harness` của snapshot cũ để chạy lại baseline. Job có task thuộc nhóm này dùng thêm `local_observer.py` trong snapshot local. Với K36–K37, bộ chấm cần hai dấu SHA-256 của cây `/app/files` trước và sau khi agent chạy trong `agent/local-files.json`. Nếu đầu ra đúng mà thiếu bằng chứng này, chạy lại task trong job mới.

Chạy các lượt đối chứng model lần lượt trên cùng key. Dùng `-n` bên trong mỗi job để các trial cùng dùng một bộ điều phối hạn mức gateway.

Có thể lặp `--task` để chạy một tập con, chẳng hạn khi thử lại phần job bị ngắt. Dùng tên lượt mới và giữ cùng phiên bản mã nguồn, model và tùy chọn agent khi cần gộp điểm từ các tập bổ sung nhau.

Để chạy lại với đúng mã của một lượt trước, truyền `--agent-source .harness-runs/local/<name>/agent-src/personal_harness` cùng các tùy chọn model và agent của lượt đó. Runner tạo snapshot mới từ thư mục gói này.

Runner sao chép task đã chọn, giữ cấu hình và checksum phát hành, rồi chạy `track2 run` trên bản sao. Harbor thu các artifact do task public công bố sau pha agent. Bộ chấm trên host đọc các artifact khi trial tương ứng kết thúc. Ground truth mặc định ở `ground-truth/public`. Báo cáo JSON, dấu vân tay mã agent và job thử nghiệm nằm trong `.harness-runs/local/<name>/`, ở ngoài `kit/`. Khi đóng gói harness, dùng package trong `src/` và các tệp cài đặt của dự án. Công cụ `local_eval/`, ground truth và các lượt thử local nằm ngoài phần đóng gói.

Điểm 1 yêu cầu snapshot ứng dụng hoàn chỉnh đúng với bản tham chiếu, đủ tệp JSON theo đề và giữ nguyên các tệp nguồn ở các task có yêu cầu đó. Các danh sách JSON được so không phụ thuộc thứ tự nhưng vẫn kiểm số lần xuất hiện. Phiếu kho được nối với các dòng hàng theo nội dung nghiệp vụ để chấp nhận ID tự sinh khác nhau. Với form desktop, bộ chấm chấp nhận số có dấu chấm ngăn nghìn và hậu tố `đ` theo đề.

Nhóm `payments` đối chiếu quyết định, mã lý do, số tiền, báo cáo, nhật ký desktop và thư gửi theo artifact yêu cầu của từng họ. CSV yêu cầu đúng tiêu đề, đủ một dòng cho mỗi mã và số tiền dạng số nguyên. Thư gửi được đối chiếu theo người nhận, mã thư gốc và ba dòng nhãn. Bộ chấm giữ số lần gửi và chấp nhận thứ tự gửi, ID tự sinh và thời điểm gửi khác nhau. Với task yêu cầu giữ nguồn, bộ chấm so SHA-256 của toàn bộ cây tệp đã thu.

Nhóm `desktop` kiểm tra báo cáo JSON, toàn bộ diff ứng dụng và nhật ký desktop đã thu đủ. Điểm dựa trên quyết định và mã lý do, biến động quỹ phép, yêu cầu hỗ trợ đã đóng, thư gửi đúng người nhận và mã thư gốc, tiêu đề có nội dung và các dòng nhãn tiếng Việt theo đề. Bộ chấm chấp nhận thứ tự danh sách, thứ tự gửi và các ID, thời điểm tự sinh khác nhau. Các thư trùng và thay đổi bản ghi ngoài phạm vi đều làm mất điểm.

Nhóm `x11` chấm 8 task K14–K17 từ diff hoàn chỉnh do dịch vụ `gui` xuất. Form phải có đủ các trường đã lưu. Tỷ suất chấp nhận dấu phẩy hoặc dấu chấm với hai chữ số thập phân. Số tiền hợp đồng chấp nhận dấu chấm ngăn nghìn và hậu tố `đ`. Tên cửa hàng hóa đơn chấp nhận cách viết hoa khác nhau. Với đơn nghỉ phép, bộ chấm đối chiếu từng quyết định, mã lý do, hai số đếm JSON và toàn bộ diff để phát hiện thay đổi bảng công hoặc đơn ngoài phạm vi. Diff cung cấp trạng thái trước và sau. Thao tác lật trang và điều khiển được xem lại qua trajectory khi phân tích lượt chạy.

Nhóm `web` chấm 18 task K18–K22 từ báo cáo JSON và diff hoàn chỉnh của dịch vụ `shop` hoặc `mail`. Bộ chấm nối các dòng hàng, phiếu hoàn và thư với bản ghi nghiệp vụ để chấp nhận ID tự sinh, thứ tự thao tác và thời gian ghi khác nhau. Thư phải đúng người nhận, mã thư gốc, số lần gửi và các dòng nhãn đề yêu cầu. Task giảm giá có thể đóng yêu cầu trong phạm vi khi diff và nhật ký khớp. Với đơn B2B và bảo hành, bộ chấm đối chiếu checksum bảng tính gốc. Với hồ sơ dự thầu, bộ chấm kiểm đúng tên và checksum từng tệp trong gói nộp cùng toàn bộ cây hồ sơ gốc.

Nhóm `spreadsheets` chấm 10 task K23–K27. Cài thư viện đọc XLSX vào môi trường Python trên host.

```bash
python -m pip install openpyxl==3.1.5 defusedxml==0.7.1
```

Với workbook cập nhật, bộ chấm so các sheet, giá trị và kiểu ô, vị trí và thứ tự dòng, vùng gộp ô. Bảng lương được so theo mã nhân viên, giữ đúng thứ tự cột ở sheet đầu, kiểm đủ các khoản tiền là số nguyên đã lưu và đối chiếu SHA-256 tệp chấm công gốc. Khi đề cho phép tính lại công thức, bộ chấm dùng LibreOffice trong image môi trường Track 2 đã có trên host, chạy Docker với mạng tắt và chỉ truyền bản sao workbook qua stdin. Nếu công cụ tính lại không chạy được, điều kiện đó thiếu bằng chứng.

Nhóm `documents` chấm 8 task K28–K32. Bộ chấm kiểm cột và số dòng CSV, mã phiếu có số 0 đầu, giá trị nguyên văn trong TXT và checksum của PDF gốc ở các task yêu cầu giữ tệp. CSV không có thứ tự bắt buộc được so theo nội dung và số lần xuất hiện. Hai ngoại lệ về người nộp áp dụng theo [PUBLIC_TASKS.md](../docs/evaluation/PUBLIC_TASKS.md#đọc-ảnh-và-pdf-từ-tệp-8-task). Bảng tổng theo cửa hàng phải có đúng sheet, tiêu đề và từng cặp tên với số tiền. Công thức trong bảng được tính lại bằng LibreOffice cách ly như nhóm bảng tính.

Bộ chấm kiểm số phiếu giao và các dòng hàng của phiếu nhập. Ô ghi chú tự do có thể khác giữa các lượt. Bộ chấm chấp nhận hủy phiếu nhập sai khi dòng hủy đảo đúng phiếu được lập trong lượt và có phiếu thay thế của cùng đơn, kho và phiếu giao. Với phiếu kiểm kê, quy chế cho phép lập phiếu bù, nên đối chiếu tổng điều chỉnh theo mã hàng, kho và số biên bản.

| Trạng thái | Ý nghĩa |
| --- | --- |
| `pass` | Đủ bằng chứng, mọi điều kiện đều đạt. Điểm 1. |
| `wrong_output`, `missing_output` | Đầu ra sai hoặc thiếu sau khi đã thu artifact. Điểm 0. |
| `evidence_missing`, `reference_insufficient` | Thiếu dữ liệu thu được hoặc ground truth để cho điểm. |
| `run_error`, `run_missing`, `task_mismatch`, `ambiguous_run` | Lượt chạy lỗi, chưa hoàn thành, sai checksum hoặc có nhiều lượt hoàn tất. |

`score-progress.json` cập nhật khi Harbor lưu thêm hoặc thay kết quả trial. Nếu các tệp kết quả thay đổi trong lúc tính điểm, lần lấy mẫu tiếp theo sẽ tính lại. Khi job kết thúc, `score.json` lưu mã băm bộ quy tắc và manifest ground truth, chi tiết từng điều kiện, các lần thử của từng task, thời gian pha agent và lỗi API ghi trong trajectory. So sánh baseline và bản cuối trên cùng bộ mã băm. Lệnh trả mã thoát 0 khi mọi task được chọn đều đạt 1, mã 1 nếu còn task sai hoặc chưa chấm được, hoặc mã lỗi của runner khi runner thất bại.

Có thể lặp `--job` khi dùng các lượt baseline cùng cấu hình đã chạy trên các tập task bổ sung nhau. Báo cáo giữ đường dẫn của mỗi trial và đánh dấu mơ hồ nếu một task có nhiều lượt hoàn tất ở các job được chỉ định.

Khi chạy lại một task, ghi job cũ trước và job chạy lại sau, rồi thêm `--latest-completed` để chọn trial hoàn tất ở job được liệt kê sau. Chế độ này yêu cầu mã agent, model và tham số agent giống nhau. Có thể dùng `-n 1` khi chạy lại riêng một task gặp lỗi gateway.

Runner lưu `model-options.json` với danh sách model VNPT đã cấu hình. Khi gộp lượt, runner kiểm cả danh sách này nếu có, địa chỉ gateway, giao thức API và tham số agent. Tệp model chỉ chứa tên model công khai.

Để chạy lại với cấu hình xác nhận 0.24.0, dùng 32 yêu cầu model và hai task đồng thời. Giữ `--ak max_turns=32` cho các lượt chạy lại riêng. [Kết quả từng task và các lần thử](../docs/evaluation/EXPERIMENT.md#xác-nhận-1616-trên-0240)

```bash
track2 local run --group inventory -n 2 --ak max_turns=32 --name inventory-verify
track2 local run --task d1.nhap-kho-theo-giao-hang.s0106 -n 1 \
  --ak max_turns=32 --name inventory-verify-retry
track2 local score --group inventory --latest-completed --name inventory-verify-score \
  --job .harness-runs/local/inventory-verify/jobs/public \
  --job .harness-runs/local/inventory-verify-retry/jobs/public
```

```bash
python -m unittest discover -s local_eval -v
```
