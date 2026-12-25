# Thể lệ và Quy định Track 2 — VNPT AI Hackathon 2026

Tài liệu tổng hợp thể lệ cuộc thi và phạm vi kỹ thuật áp dụng cho repository `vnpt-personal-harness`. Đối chiếu kèm đặc tả API tại [VNPT-AI-Hackathon-2026_LLM-API-Integration_v1.2.md](VNPT-AI-Hackathon-2026_LLM-API-Integration_v1.2.md).

## 1. Thể lệ cuộc thi

- **Mục tiêu Track 2**: Đánh giá năng lực xây dựng hệ thống AI Agent có khả năng tự chủ thực hiện các nhiệm vụ thực tế trên môi trường máy tính.
- **Nhiệm vụ của đội thi**: Xây dựng hệ thống điều phối AI Agent (Harness), sử dụng mô hình AI của VNPT AI kết hợp với các công cụ được cung cấp để phân tích yêu cầu, lập kế hoạch, thực hiện các thao tác và hoàn thành nhiệm vụ nhiều bước một cách tự động.
- **Nhiệm vụ (Task)**: Mỗi nhiệm vụ được mô tả bằng tiếng Việt và thực hiện trong một Docker container riêng biệt. Tùy theo đặc thù nhiệm vụ, môi trường thực thi có thể bao gồm ứng dụng web, tệp dữ liệu, hình ảnh, tài liệu PDF hoặc giao diện đồ họa (GUI).
- **Cơ chế thực thi**: Harness tiếp nhận đề bài, điều phối mô hình AI và các công cụ để tự động thực hiện các thao tác cần thiết như chạy lệnh shell, đọc và xử lý tệp, phân tích hình ảnh, tương tác với ứng dụng web hoặc thao tác trên giao diện đồ họa.
- **Kết quả thực thi**: Harness phải tạo ra và lưu kết quả trực tiếp trong môi trường thực thi, đáp ứng các yêu cầu cụ thể của từng nhiệm vụ.
- **Cơ chế đánh giá**: Bộ chấm điểm (Grader) đánh giá dựa trên kết quả thực tế được tạo ra trong môi trường thực thi, chẳng hạn như tệp đầu ra tại thư mục `/app/output` hoặc dữ liệu đã được cập nhật trên ứng dụng web. Nội dung phản hồi hoặc thông báo hoàn thành nhiệm vụ do Harness tạo ra **không** được sử dụng làm căn cứ chấm điểm.

## 2. Quy định công nghệ & Phạm vi

### 2.1. Mô hình AI và gateway
- Mọi yêu cầu gọi mô hình phải đi qua gateway của BTC bằng API key của đội.
- Đội được lựa chọn và kết hợp các mô hình trong danh sách **3 mô hình VNPT AI** do BTC cung cấp; không được sử dụng mô hình khác.
- Chi tiết 3 mô hình, endpoint và quota theo [VNPT-AI-Hackathon-2026_LLM-API-Integration_v1.2.md](VNPT-AI-Hackathon-2026_LLM-API-Integration_v1.2.md):
  - `vnptai-hackathon-2026/v-flash` (128K token, bật/tắt suy luận)
  - `vnptai-hackathon-2026/v-swift` (64K token, bật/tắt suy luận)
  - `vnptai-hackathon-2026/v-pro` (64K token, suy luận `low` / `medium` / `xhigh`)
  - Endpoint tương thích OpenAI Chat Completions: `https://api.genai.vnpt.vn/llm/v1`
  - Hạn mức chung: 200.000 token/phút và 20 yêu cầu/phút (khi dùng cả 3 mô hình, phân bổ theo tỉ lệ 6:5:4 cho V Flash / V Swift / V Pro: 80.000 / 66.700 / 53.300 token/phút và 60M / 50M / 40M token/ngày).

### 2.2. Thời gian và kết nối
- Mỗi lượt chạy một nhiệm vụ có tối đa **10 phút** (600 giây). Hết thời gian, bộ chấm đánh giá kết quả tại thời điểm dừng.
- **Container nhiệm vụ** chỉ được kết nối đến các dịch vụ phục vụ nhiệm vụ và kho gói phần mềm được cho phép (`pip`, `apt`).
- **Tiến trình harness** (theo starter kit `kit/README.md`, nằm ngoài git) chỉ làm việc với container qua `environment.exec(...)`, `environment.upload_file(...)`, `environment.download_file(...)`; chỉ gọi mạng tới gateway qua `self.model_connection` và `VNPTAI_MODELS`; không đọc tệp trên máy host, không gọi `docker`.

### 2.3. Nộp bài
- **Vòng 1**: Nộp kết quả tối đa **5 lần mỗi ngày**. Theo starter kit `kit/README.md`, lượt nộp tính theo giờ Việt Nam, gói nộp tối đa 200 MB và bảng xếp hạng vòng 1 lấy điểm cao nhất trong các batch đã chấm.
- **Vòng 2**: Nộp gói harness dạng **ZIP** tối đa **3 lần** trước thời hạn chốt bài (đóng băng phiên bản), với đầy đủ Docker image, mã nguồn và tài liệu theo hướng dẫn. BTC sử dụng **bài nộp cuối cùng**.

### 2.4. Xếp hạng và xét giải
- Thứ hạng chung cuộc và kết quả xét giải được chốt theo tổng điểm **vòng 2**.
- Nếu bằng điểm, đội nộp phiên bản cuối cùng **sớm hơn** được xếp trên.
- Phần thuyết trình và trình diễn tại chung kết **không tính điểm**, không làm thay đổi thứ hạng.

### 2.5. Các hành vi dẫn đến bị loại
TUYỆT ĐỐI tránh mọi thiết kế, mã nguồn hoặc thao tác thuộc các nhóm sau:
1. Sử dụng mô hình ngoài danh sách 3 mô hình VNPT AI do BTC cung cấp.
2. Truy cập mạng ngoài phạm vi cho phép.
3. Thay đổi giới hạn hoặc cấu hình chuẩn (ví dụ: sửa `kit/track2.json`, `kit/tasks/`, `kit/RELEASE`, `kit/CHECKSUMS.json`, `kit/IMAGES.txt` hoặc giới hạn thời gian 10 phút).
4. Đọc hay can thiệp bộ chấm (grader/verifier) hoặc sửa kết quả/trajectory trong thư mục job sau khi chạy.
5. Cài sẵn lời giải cho từng nhiệm vụ cụ thể (hard-code đáp án, nhánh xử lý riêng theo task ID/nội dung).
