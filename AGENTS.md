# Hướng dẫn dành cho AI — VNPT Personal Harness (Track 2)

Tệp điều hướng cho AI coding agent làm việc trong repository `vnpt-personal-harness` (VNPT AI Hackathon 2026 — Track 2: The Builder).

## 1. Tài liệu bắt buộc đọc trước khi thiết kế hoặc sửa mã

Đọc đúng tài liệu tương ứng trong `docs/` và gốc repo trước khi đề xuất kiến trúc, chỉnh sửa harness hoặc chạy thử nghiệm:

| Tài liệu | Khi nào cần đọc |
| --- | --- |
| [docs/VNPT-AI-Hackathon-2026_Track-2-Rules.md](docs/VNPT-AI-Hackathon-2026_Track-2-Rules.md) | **Luôn đọc** khi sửa prompt, tool, điều phối, luồng mạng, đóng gói hoặc quy trình chấm/nộp bài (thể lệ, phạm vi công nghệ, giới hạn 10 phút, vòng 1/2, hành vi bị loại). |
| [docs/VNPT-AI-Hackathon-2026_LLM-API-Integration_v1.2.md](docs/VNPT-AI-Hackathon-2026_LLM-API-Integration_v1.2.md) | Khi chạm tới lời gọi LLM, chọn model, `reasoning_effort` / `enable_thinking`, gửi ảnh, tool calling, xử lý mã lỗi, quota hoặc timeout/retry. |
| [README.md](README.md) | Khi cần tổng quan các công cụ hiện có, cách cài đặt và lệnh chạy `track2`. |
| [BASELINE.md](docs/evaluation/BASELINE.md) | Khi đối chiếu mốc điểm baseline trên 6 task example và cấu hình `max_turns`. |
| [EXPERIMENT.md](docs/evaluation/EXPERIMENT.md) | Khi phân tích kết quả thử nghiệm và trajectory các lượt trước. |
| [pyproject.toml](pyproject.toml) | Khi kiểm tra phiên bản Python (`>=3.12`) và dependencies (`harbor==0.27.0`, `openai==3.74.1`). |

## 2. Nguyên tắc bắt buộc (tóm tắt kiểm tra nhanh)

Chi tiết đầy đủ nằm tại [docs/VNPT-AI-Hackathon-2026_Track-2-Rules.md](docs/VNPT-AI-Hackathon-2026_Track-2-Rules.md). Khi làm việc trong repo:

- **Chỉ dùng 3 model VNPT AI qua gateway BTC** (`self.model_connection` + `VNPTAI_MODELS`), dùng `AsyncOpenAI`, có `timeout` cho từng request; tuyệt đối không ghi cứng, log hay commit `VNPTAI_API_KEY`.
- **Tổng quát hóa, không hard-code lời giải**: mọi cải tiến phải áp dụng theo loại nhiệm vụ/định dạng dữ liệu, không nhắm riêng vào `tasks/examples` hay `tasks/public`.
- **Ưu tiên đầu ra thực trong môi trường**: ghi và kiểm tra lại tệp/trạng thái đích (ví dụ `/app/output` hoặc ứng dụng web) sớm và đầy đủ; không dựa vào phản hồi văn bản cuối.
- **Giữ ngân sách 10 phút & tương thích Harbor**: pha agent phải nằm trong 600 giây (`minimal_harness.py` đặt `TIME_BUDGET_SECONDS = 600`, `TIMEOUT_CLEANUP_SECONDS = 5`, `MAX_TURNS = 16`), giữ `personal_harness.minimal_harness:MinimalAgent` tương thích `BaseAgent` và ghi `trajectory.json` vào `self.logs_dir` sau mỗi bước.
- **Không vi phạm phạm vi mạng và không chạm bộ chấm/`/kit/`**: container nhiệm vụ chỉ kết nối dịch vụ của task và kho gói `pip`/`apt`; tiến trình harness chỉ gọi gateway BTC; không đọc/can thiệp grader hay sửa tệp trong `/kit/` (cấu hình chuẩn, dữ liệu task, job đã chạy).
- **Sẵn sàng đóng gói vòng 2**: giữ mã nguồn, `pyproject.toml`, cài đặt và tài liệu sạch, tái lập được cho gói ZIP nộp cuối (kèm Docker image theo hướng dẫn BTC).

## 3. Điểm vào mã nguồn

- `src/personal_harness/` — mã nguồn harness; điểm vào `personal_harness.minimal_harness:MinimalAgent`.
- `tests/` — kiểm thử cục bộ cho runtime và công cụ đọc tài liệu/web.
