# VNPT Personal Harness

Harness cá nhân cho VNPT AI Hackathon 2026 Track 2. `MinimalAgent` dùng một prompt ngắn và một công cụ `run_shell` trong container. Mặc định mỗi task có tối đa 16 lượt gọi model. Pha agent có giới hạn 10 phút, gồm 5 giây dự phòng để đóng kết nối.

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
