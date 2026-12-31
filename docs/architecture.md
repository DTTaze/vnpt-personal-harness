# Kiến trúc Personal Harness

Harbor nạp lớp `MinimalAgent` qua `personal_harness.minimal_harness:MinimalAgent`. [Điểm vào](../src/personal_harness/minimal_harness.py) khai báo tùy chọn và chuyển quyền điều phối cho [vòng chạy](../src/personal_harness/agent/run_loop.py).

## Tra cứu mã nguồn

| Thư mục | Trách nhiệm |
| --- | --- |
| [agent](../src/personal_harness/agent) | Vòng đời tác vụ, trạng thái, deadline và trajectory. `gateway/` chọn model, giữ hạn mức và gọi VNPT. `turns/` lập kế hoạch và dựng yêu cầu. `tool_calls/` kiểm tra, thực thi và ghi nhận từng lời gọi công cụ. |
| [tools](../src/personal_harness/tools) | Thực thi lệnh qua Harbor, kiểm tra tham số và đọc tệp. `file_schemas.py` khai báo công cụ đọc và `files.py` xử lý kết quả container. `output/` khai báo, ghi và kiểm tra tệp đích. |
| [documents](../src/personal_harness/documents) | Nhận diện tác vụ tài liệu, đọc và đối chiếu ảnh, ghi bản chép, chuẩn bị báo cáo từ chứng từ. |
| [spreadsheets](../src/personal_harness/spreadsheets) | Nhận diện yêu cầu workbook, lập kế hoạch sửa và xác minh phạm vi ô được phép đổi. `programs/` chứa mã chạy trong container. |
| [web](../src/personal_harness/web) | `transport/` đọc và ghi qua giao diện đã quan sát. `row_reads.py` chọn hàng từ bảng hoặc chỉ mục đã lưu. `read_programs.py` chứa lệnh đọc chạy trong container. `evidence/` lưu nguồn và kết quả đối chiếu. `workflows/` xử lý quy trình như duyệt hồ sơ, đơn hàng và bảo hành. |
| [desktop](../src/personal_harness/desktop) | `interaction/` khai báo và kiểm tra thao tác desktop, gồm các công cụ X11. `workflows/` xử lý quyết định, thư, báo giá và công nợ. `screen_program/` chứa mã chụp ảnh và thao tác trong container. |
| [operations](../src/personal_harness/operations) | `tree/` lập chỉ mục, phân loại, sao chép và khôi phục cây tệp. `log_events.py` chuẩn hóa và tổng hợp nhật ký theo yêu cầu. |

## Luồng xử lý

1. Agent nhận diện nguồn, đích đầu ra và công cụ phù hợp với đề. Vòng chạy đọc nguồn ban đầu và ghi kết quả vào trajectory.
2. Mỗi lượt có kế hoạch, lịch sử đã giới hạn kích thước và tùy chọn gọi model. Gateway kiểm tra hạn mức và thời gian còn lại trước khi gửi yêu cầu.
3. Lời gọi công cụ được kiểm tra phạm vi, thực thi trong môi trường Harbor và đọc lại khi cần. Trạng thái của một lời gọi được lưu trong `ToolState`. `TurnState` giữ phần dùng chung trong lượt và `RunState` giữ bằng chứng qua các lượt.
4. Vòng chạy hoàn thiện và kiểm tra tệp đích trong thời gian còn lại. Harbor dùng tệp hoặc trạng thái đã ghi để đánh giá kết quả.

Các module `programs/`, `reader_program/`, `index_program/` và `screen_program/` cung cấp mã Python cho container. Module điều phối nhập các đoạn mã theo thứ tự khai báo và gửi chúng qua giao diện thực thi của Harbor. Schema công cụ và bằng chứng dùng để quyết định vẫn thuộc module nghiệp vụ tương ứng.

## Kiểm tra thay đổi

Chạy bộ kiểm thử trên Linux hoặc WSL sau khi cài đặt package. Lệnh kiểm thử chạy cả harness và bộ đánh giá local. Lệnh dựng wheel kiểm tra việc đóng gói các module Python.

```bash
ruff check src/personal_harness
ruff format --check --line-length 110 src/personal_harness
python scripts/verify_harness.py
uv build --wheel
```

Thêm `--coverage` vào lệnh kiểm thử khi đã cài `coverage.py`. [Đối chiếu mã nguồn với Clean Code](clean-code-audit.md)
