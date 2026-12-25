# VNPT Personal Harness

Harness cá nhân cho VNPT AI Hackathon 2026 Track 2. `MinimalAgent` đọc dữ liệu, thực thi script và kiểm tra đầu ra trong container của task. Mỗi task mặc định có tối đa 16 lượt gọi model. Pha agent có giới hạn 10 phút, gồm 5 giây dự phòng để đóng kết nối.

| Công cụ | Vai trò |
| --- | --- |
| `read_text` | Văn bản, JSON, Markdown và log theo dòng. Hỗ trợ đọc tiếp dòng dài và xem byte dạng hex. |
| `read_table` | CSV, TSV, XLSX và XLSM theo hàng, cột và sheet. Hỗ trợ chọn encoding và dấu phân cách cho CSV/TSV. |
| `read_document` | PDF theo trang và DOCX theo dòng. `max_pages` đọc theo nhóm trang PDF có lớp chữ. OCR đọc từng trang. |
| `ocr_image` | Chữ tiếng Việt và tiếng Anh trong PNG, JPEG, TIFF, BMP và WebP. Có thể chỉ định vùng ảnh. |
| `read_web` | Gửi GET tới trang của task, trả liên kết và mẫu bảng. Bảng đầy đủ được lưu trong `/tmp` để script xử lý. |
| `record_rules` | Ghi quy tắc tính cho từng khóa JSON khi đề liệt kê rõ các khóa. |
| `build_json` | Chạy script Python do model viết và lưu biến `result` vào tệp JSON theo đề. Kiểm tra các khóa được khai báo rõ trước khi ghi. |
| `run_shell` | Chạy lệnh và script trong container. Kết quả trả mã thoát, thời lượng và mẫu đầu ra có giới hạn kích thước. |

Các công cụ đọc tệp trong `/app` hoặc `/tmp` của container. PDF dùng Poppler có sẵn trong image nền. Khi thiếu `openpyxl` hoặc Tesseract, công cụ tương ứng thử cài trong container nếu môi trường cho phép. Nếu cài thất bại, công cụ trả lỗi phụ thuộc để agent có thể đổi cách xử lý.

## Cài đặt

Dùng Python 3.12 trở lên. Từ thư mục repo, cài package vào cùng môi trường Python mà lệnh `track2` của starter kit sử dụng.

```bash
python -m pip install -e .
```

## Chạy toàn bộ example

Từ thư mục gốc của starter kit, cấu hình gateway theo hướng dẫn của ban tổ chức rồi chạy toàn bộ `tasks/examples`.

```bash
track2 run -p tasks/examples --agent-import-path personal_harness.minimal_harness:MinimalAgent
```

Có thể đổi số lượt gọi model cho một job bằng `--ak max_turns=20`. Harbor dựng container và chạy verifier ở các pha riêng. [Kết quả thử các ngưỡng](BASELINE.md#thử-tăng-giới-hạn-lượt-gọi-model)

Agent dùng cấu hình gateway do Harbor cung cấp và danh sách model trong `VNPTAI_MODELS`. Harbor lưu điểm trong `jobs/<tên job>/result.json` và ghi `agent/trajectory.json` trong thư mục của mỗi lượt chạy.

Có thể đặt `--ak specialist_model=vnptai-hackathon-2026/v-pro` để dùng V Pro từ khi lượt chạy chuyển sang lập quy tắc, viết script JSON hoặc đối soát đầu ra. Model chính phụ trách các lượt trước khi chuyển giao. Model bổ sung phải có trong `VNPTAI_MODELS`. Ngân sách lượt gọi áp dụng chung, kể cả các lần thử lại, và trajectory ghi model cùng lượng token của từng lượt.
