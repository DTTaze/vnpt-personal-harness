# VNPT Personal Harness

Harness cá nhân cho VNPT AI Hackathon 2026 Track 2, dùng `PersonalAgent` của Harbor để chạy công cụ trong container, theo dõi tiến độ từng đầu ra và ghi `trajectory.json`.

## Cài đặt

Dùng Python 3.12 trở lên. Từ thư mục repo, cài package vào cùng môi trường Python mà lệnh `track2` của starter kit sử dụng.

```bash
python -m pip install -e .
```

## Chạy với starter kit

Từ thư mục gốc của starter kit do ban tổ chức cấp, cấu hình gateway theo hướng dẫn của kit rồi chạy các bài mẫu.

```bash
track2 run -p tasks/examples --agent-import-path personal_harness.agent:PersonalAgent
```

Agent nhận URL và API key qua `self.model_connection` của Harbor. Biến `VNPTAI_MODELS` của kit cung cấp danh sách model được phép. Giữ thông tin xác thực trong cấu hình cục bộ của kit và giữ dữ liệu, job cùng ZIP nộp bài ngoài repo này.

## Kiểm tra

Từ thư mục repo, chạy bộ test CPU bằng lệnh sau. Dùng Linux hoặc WSL để chạy cả các ca kiểm tra công cụ shell và đọc tệp trong môi trường Linux.

```bash
python -m unittest discover -s tests -v
```

Mã nguồn nằm trong `src/personal_harness/`. `agent.py` điều phối lượt chạy, `prompts.py` chứa chỉ dẫn cho model và `tools.py` điều phối công cụ. Các mô-đun còn lại xử lý đầu ra shell, đọc và tìm đầu ra đã lưu, tiến độ và trace.
