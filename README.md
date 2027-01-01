# VNPT Personal Harness

**Public Test đạt 63,7/100** trên bộ 100 task với harness `0.66.0`. [Chi tiết batch nộp](docs/evaluation/EXPERIMENT.md#public-test-100-task)

Harness cá nhân cho VNPT AI Hackathon 2026 Track 2. `MinimalAgent` đọc dữ liệu, thực thi script và kiểm tra đầu ra trong container của task. Mỗi task mặc định có tối đa 16 lượt gọi model. Pha agent có giới hạn 10 phút, gồm 5 giây dự phòng để đóng kết nối.

| Công cụ | Vai trò |
| --- | --- |
| `read_text` | Văn bản, JSON, Markdown và log theo dòng. Hỗ trợ dòng dài, byte dạng hex và so mẫu theo nhiều bảng mã. |
| `read_table` | CSV, TSV, XLSX và XLSM theo hàng, cột và sheet. Với Excel, `overview=true` lấy mẫu nhiều sheet và các giá trị khác nhau trong cột ghi chú hoặc trạng thái. Hỗ trợ chọn encoding và dấu phân cách cho CSV/TSV. |
| `read_document` | PDF theo trang và DOCX theo dòng. `max_pages` đọc theo nhóm trang PDF có lớp chữ. OCR đọc từng trang. |
| `ocr_image` | Đọc chữ tiếng Việt và tiếng Anh trong ảnh hoặc một trang PDF. Có thể chọn vùng, lọc nền và giới hạn ký tự cần nhận dạng. |
| `view_image` | Gửi ảnh, vùng ảnh phóng to hoặc một trang PDF đến model VNPT. Ảnh toàn cảnh có thể kèm thước để chọn vùng theo pixel gốc. |
| `view_screen` | Bấm theo tọa độ hoặc nhãn, chọn mục menu, điền ô Unicode và gửi phím trên X11. Trả ảnh sau thao tác, có thể phóng vùng và nhận diện nhãn theo tọa độ gốc. |
| `view_remote_screen` | Gộp thao tác, bấm theo nhãn OCR, tìm chữ, điền biểu mẫu và chụp ảnh giữa lô. Đọc token trong container và lưu ảnh gốc ở `/tmp` để xem lại. |
| `record_image_text` | Ghi bản chép từ ảnh vào tệp JSON tạm trong container để dùng lại khi đối chiếu và tính toán. |
| `read_web` | Gửi GET theo nhóm tới dịch vụ task để đọc các trang, biểu mẫu và dữ liệu JSON. `download_attachments=true` tải tệp từ liên kết trên trang. Bảng, JSON đầy đủ và tệp tải về nằm trong `/tmp`. |
| `read_web_rows` | Mở liên kết chi tiết từ tối đa 32 hàng của bảng đã đọc. Chọn theo số hàng hoặc tiền tố trong một cột. Lô nhiều trang có chỉ mục nội dung và tệp tải theo từng trang. |
| `submit_web_form` | Gửi form POST đã đọc với cookie phiên và trường ẩn. Trả form xác nhận nếu ứng dụng cần thao tác tiếp. |
| `record_web_plan` | Lưu giá trị, căn cứ và kiểm tra phạm vi trước khi ghi vào ứng dụng ở tác vụ yêu cầu đối chiếu dữ liệu và giới hạn thao tác. |
| `submit_web_json` | Gửi POST JSON theo lời gọi đã thấy trong mã giao diện cùng origin. Trả dữ liệu phản hồi, gồm mã bản ghi khi dịch vụ trả mã. |
| `index_pdfs`, `view_pdf_matches` | Lưu chỉ mục trang PDF dưới dạng JSON ở `index_path` và dùng lại OCR của trang scan đã xử lý. Ghép các dòng khớp từ khóa thành ảnh để kiểm mã và dấu chọn của từng tệp. |
| `record_rules` | Ghi quy tắc tính cho từng khóa JSON khi đề liệt kê rõ các khóa. |
| `build_json` | Chạy script Python do model viết và lưu biến `result` vào tệp JSON theo đề. Kiểm tra các khóa được khai báo rõ trước khi ghi. |
| `write_outputs` | Chạy script ghi các tệp đích và kiểm tra ngay trong container khi bài xử lý tệp cần chuyển từ khảo sát sang ghi kết quả. |
| `select_versions` | Chọn phiên bản theo nhóm, nhãn ngày và mốc thời gian do model xác định từ đề. |
| `classify_tree` | Kết hợp nhãn đọc từ ảnh với dữ liệu tra cứu để phân loại tệp và ghi báo cáo cùng các bản sao. |
| `save_copies` | Sao chép theo danh sách đường dẫn, ghi báo cáo và đối chiếu nội dung bằng SHA-256. |
| `restore_layers` | Dựng cây đích từ bản toàn phần và các bản gia tăng, xử lý dấu xóa và kiểm tra hash. Khi chỉ mục đầy đủ có một bảng kê phù hợp, công cụ chọn chuỗi theo ngày `cutoff`, danh sách đình chỉ `blocked` và kết quả kiểm tra SHA-256. Nếu có nhiều nhánh hợp lệ, công cụ báo lỗi để kiểm tra lại. |
| `summarize_logs` | Tổng hợp nhật ký ISO, JSON Lines, ngoặc vuông và khóa–giá trị. Model cung cấp múi giờ, ánh xạ, thời điểm bàn giao, mức độ, ngoại lệ, lịch miễn trừ và các trường báo cáo. |
| `run_shell` | Chạy lệnh và script trong container. Kết quả trả mã thoát, thời lượng và mẫu đầu ra có giới hạn kích thước. |

Với bài xử lý nhiều tệp, agent có thể lập chỉ mục tạm trong container và bật công cụ phù hợp với yêu cầu đầu ra. Khi chạy thử bằng [track2 local](local_eval/README.md), CLI mặc định truyền `max_turns=24` và dùng V Pro bổ trợ. Giới hạn 600 giây vẫn áp dụng cho mỗi task.

Từ 0.66.0, [thư viện kỹ năng vận hành](src/personal_harness/operations/skills.py) tập hợp quy tắc rút từ các lỗi đã quan sát. Mỗi kỹ năng gắn với một công cụ, có hướng dẫn trước khi ghi và tiêu chí rà soát sau khi ghi. Khi bổ sung kinh nghiệm, dùng dữ liệu giả trong test để mô tả lỗi, xác định điều kiện kiểm tra được rồi cập nhật kỹ năng tương ứng. Agent không đọc job cũ hoặc học tự động từ điểm.

Với `select_versions`, `classify_tree`, `restore_layers` và `summarize_logs`, khi chỉ mục đầy đủ và công cụ ghi thành công, agent kiểm tra điều kiện riêng của thao tác. Ví dụ, chọn phiên bản phải có kết quả và không còn tài liệu chưa phân tích. Trajectory ghi `verified_plan` khi đủ điều kiện. Từ đó, kể cả trong cùng phản hồi, agent chỉ cho phép đọc hoặc sửa có lý do qua công cụ đã dùng. Trường `revision_evidence` phải có nội dung và kế hoạch phải thay đổi. Harness kiểm tra được cấu trúc và một số ràng buộc như mốc ngày. Độ chính xác của lý do, OCR và nhãn vẫn phụ thuộc model.

Các công cụ đọc tệp trong `/app` hoặc `/tmp` của container. PDF dùng Poppler và `view_image` dùng ImageMagick. Khi thiếu `openpyxl` hoặc Tesseract, công cụ tương ứng thử cài trong container nếu môi trường cho phép. `run_shell` và `build_json` dùng lại bản `openpyxl` do `read_table` đã cài.

## Cài đặt

Dùng Python 3.12 trở lên. Từ thư mục repo, cài package vào cùng môi trường Python mà lệnh `track2` của starter kit sử dụng.

```bash
python -m pip install -e .
```

## Cấu trúc mã nguồn

Harbor nạp agent qua `personal_harness.minimal_harness:MinimalAgent`. [Vòng chạy](src/personal_harness/agent/run_loop.py) chuẩn bị nguồn, điều phối từng lượt model và gọi công cụ trong ngân sách thời gian của Harbor. Mỗi lượt lưu kết quả vào `trajectory.json` trong thư mục log của task.

- [agent](src/personal_harness/agent) quản lý vòng đời tác vụ, gateway, lượt model và lời gọi công cụ.
- [tools](src/personal_harness/tools) thực thi công cụ qua Harbor và kiểm tra tệp đầu ra.
- [documents](src/personal_harness/documents), [spreadsheets](src/personal_harness/spreadsheets), [web](src/personal_harness/web), [desktop](src/personal_harness/desktop) và [operations](src/personal_harness/operations) chứa quy trình theo từng miền.

[Cấu trúc chi tiết và luồng xử lý](docs/architecture.md)

Báo cáo đánh giá nằm trong [docs/evaluation](docs/evaluation), gồm [baseline](docs/evaluation/BASELINE.md), [lịch sử thử nghiệm](docs/evaluation/EXPERIMENT.md) và [danh mục task public](docs/evaluation/PUBLIC_TASKS.md).

Chạy kiểm thử harness và bộ đánh giá local trên Linux hoặc WSL sau khi cài package. Các ca kiểm thử mô phỏng lượt gọi gateway và thao tác của Harbor.

```bash
python scripts/verify_harness.py
```

Thêm `--coverage` khi đã cài `coverage.py` để xem các nhánh chưa được thực thi. [Đối chiếu mã nguồn với Clean Code](docs/clean-code-audit.md)

## Chạy toàn bộ example

Từ thư mục gốc của starter kit, cấu hình gateway theo hướng dẫn của ban tổ chức, đặt V Swift đứng đầu `VNPTAI_MODELS` và thêm V Pro vào danh sách. Chạy toàn bộ `tasks/examples` tuần tự với cấu hình xác minh.

```bash
LITELLM_LOCAL_MODEL_COST_MAP=True track2 run -p tasks/examples \
  --agent-import-path personal_harness.minimal_harness:MinimalAgent -n 1 \
  --ak max_turns=24 --ak specialist_model=vnptai-hackathon-2026/v-pro
```

Agent mặc định có 16 lượt gọi nếu bỏ `--ak max_turns`. Harbor dựng container và chạy verifier ở các pha riêng. [Kết quả các lần thử](docs/evaluation/EXPERIMENT.md)

Agent dùng cấu hình gateway do Harbor cung cấp và danh sách model trong `VNPTAI_MODELS`. Harbor lưu điểm trong `jobs/<tên job>/result.json` và ghi `agent/trajectory.json` trong thư mục của mỗi lượt chạy.

Khi có trong `VNPTAI_MODELS`, V Pro được ưu tiên cho tác vụ X11, còn V Swift xử lý tác vụ cập nhật dịch vụ web. Với tác vụ web, agent có thể dùng V Pro để đọc ảnh, tính toán hoặc đối soát ở những bước cần thiết. Tác vụ khác bắt đầu bằng model do Harbor cung cấp. Dùng `--ak initial_model=…` hoặc `--ak specialist_model=…` để chọn rõ model.

Trong cùng tiến trình Harbor, các agent dùng chung bộ điều phối số lượt và token. Agent có thể chọn một model hợp lệ khác còn hạn mức, cập nhật ước tính bằng usage của gateway và chờ theo `Retry-After` khi gặp 429. Ngân sách lượt gọi tính cả các lần thử lại. Trajectory ghi model, lý do chọn model, thời gian chờ hạn mức, token và kết quả kiểm tra tệp trong container.

## Chấm local các nhóm public

Dùng `track2 local` để chấm nhóm Hàng hóa và kho (`inventory`), Duyệt chi và thanh toán (`payments`), Thao tác qua desktop ảo (`desktop`), Thao tác qua X11 (`x11`), Thao tác trên ứng dụng web (`web`), Xử lý bảng tính (`spreadsheets`), Đọc ảnh và PDF từ tệp (`documents`), Xử lý cây tệp và dữ liệu vận hành (`operations`) hoặc đủ 100 task public (`all`). Có thể chạy song song, chạy tuần tự với `-n 1` và chấm lại artifact của job public đã có. [Cách chạy và đọc điểm local theo ground truth](local_eval/README.md)
