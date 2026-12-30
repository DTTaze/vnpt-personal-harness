# Hướng dẫn nộp bài vòng 2 - Track 2 The Builder

Bản Markdown theo tài liệu Submission Guideline, vòng 2 (Private Test), phiên bản 1.0, tháng 12/2026. [PDF gốc từ BTC](VNPT-AI-Hackathon-2026_Track-2-Round-2-Submission.pdf)

## 1. Hình thức và thời hạn nộp

- Nộp hai tệp trên Google Drive: `code.zip` (tối đa 1 GB) và `image.tar.gz` (tối đa 2 GB). Điền liên kết và SHA-256 của từng tệp trên portal.
- Cổng nhận bài từ **00:00 đến 23:59 ngày 31/12/2026**. Mỗi đội nộp tối đa 3 lần và BTC tính lần nộp cuối. Sau 23:59 không thể sửa hoặc nộp bổ sung.
- BTC dùng chính image đã nộp để chạy bộ task private và gọi harness như lệnh `track2` ở vòng 1. BTC dùng mã nguồn trong ZIP để kiểm tra.

## 2. Nội dung `code.zip`

| Thành phần bắt buộc | Yêu cầu |
| --- | --- |
| `submission.json` | Đặt ở gốc ZIP. |
| Mã nguồn harness | Khớp từng tệp với mã trong image. |
| `Dockerfile` | Bản đã dùng để dựng image nộp. |
| `requirements.txt` hoặc `pyproject.toml` | Danh sách thư viện. |
| `README.md` | Cách dựng image từ mã nguồn. |
| `bao_cao_ky_thuat.pdf` | Đặt ở gốc ZIP, tối đa 5 trang. |

Thư mục gói xác định bởi `agent_import_path` phải nằm cạnh `submission.json` trong ZIP và nằm ngay trong `WORKDIR` của image. BTC đối chiếu đường dẫn tương đối và nội dung của từng tệp giữa hai thư mục đó. Với repo này, thư mục cần đối chiếu là `personal_harness/`, lấy từ `src/personal_harness/`.

Loại API key, `api-keys.json`, `.env.team` và mọi bí mật khác khỏi ZIP và image. Khi dựng image, chỉ sao chép phần mã và tệp cần thiết để cài thư viện. Giữ `kit/` ngoài image.

## 3. Tệp `submission.json`

Đặt ở gốc ZIP. `agent_import_path` là chuỗi `module:Lớp` dùng với `--agent-import-path` ở vòng 1. Lớp phải import được từ `WORKDIR` của image. Giá trị ứng với điểm vào hiện tại của repo như sau.

```json
{"agent_import_path": "personal_harness.minimal_harness:MinimalAgent"}
```

## 4. Báo cáo kỹ thuật

| Phần | Nội dung |
| --- | --- |
| Thông tin đội | Email tài khoản đăng ký, tên đội và thành viên. |
| Tổng quan harness | Kiến trúc, luồng xử lý một task, cách dùng mô hình và cách tương tác với dòng lệnh, tệp, màn hình trong task. |
| Thành phần bên ngoài | Tên, phiên bản, giấy phép của mã nguồn mở, harness hoặc framework đã dùng hay mở rộng, và phần đội tự phát triển. |
| Kết quả vòng 1 | Điểm vòng public. |
| Cam kết | Chỉ dùng ba mô hình VNPT AI qua gateway BTC. Không dùng mô hình hoặc dịch vụ AI khác và không ghi sẵn đáp án. |

## 5. Yêu cầu với image

| Yêu cầu | Chi tiết |
| --- | --- |
| Số lượng và nền tảng | Đúng một image `linux/amd64` trong `image.tar.gz`. |
| Python và Harbor | Python 3.12 và `harbor==0.27.0` cài sẵn. |
| Mã harness | Đặt `WORKDIR` và đặt gói harness trong thư mục này. UID 65534 phải đọc được mã. |
| Thư viện | Cài sẵn trong image vì khi chạy không có mạng để cài thêm. |
| Tên image | Đội tự đặt, ví dụ `harness:v1`. Tránh tiền tố `btc-`, `doi/` và tên image có sẵn như `python`, `ubuntu`. |
| `VOLUME` | Không dùng. |
| `ENTRYPOINT`, `CMD` | Có thể bỏ qua. BTC gọi harness theo `submission.json`. |

## 6. Môi trường chạy ở vòng 2

### 6.1. Container harness

- Mỗi task có một container harness riêng, không có mạng ngoài, chạy với UID 65534. Hệ thống tệp chỉ đọc, trừ `/tmp` (1 GB), `/work` (1 GB, là `HOME`) và `self.logs_dir`.
- Tài nguyên tối đa là 2 vCPU và 4 GB RAM. Dữ liệu trong `/tmp` và `/work` tính vào 4 GB RAM.
- Thời hạn mỗi task theo `task.toml`, như vòng public. Ghi `trajectory.json` vào `self.logs_dir`.
- Lấy cấu hình gateway từ `self.model_connection` và danh sách mô hình từ `VNPTAI_MODELS`. Gateway chỉ chấp nhận `POST /v1/chat/completions` và `GET /v1/models`.
- BTC truyền các tên trong `VNPTAI_MODELS` theo thứ tự dưới đây. `model_connection.model_id` mặc định là V Flash. Kiểm tra việc chọn đúng tên mô hình khi thứ tự khác cấu hình vòng 1.

  1. `vnptai-hackathon-2026/v-flash`
  2. `vnptai-hackathon-2026/v-swift`
  3. `vnptai-hackathon-2026/v-pro`

### 6.2. Container task

- Dùng `environment.exec`, `environment.upload_file`, `environment.upload_dir`, `environment.download_file` và `environment.download_dir`. `exec` mặc định chạy với người dùng root của container task. Tham số `user` dùng như vòng 1.
- Container task không có mạng ngoài, kể cả PyPI và Debian. Có thể chuẩn bị công cụ trong image harness rồi chuyển qua `upload_file` hoặc `upload_dir`.
- Với task GUI, chỉ dùng ảnh chụp màn hình và thao tác chuột, bàn phím.

### 6.3. Hạn mức gọi mô hình

- Mỗi task có hạn mức riêng, dùng chung cho ba mô hình. Tối đa **30 request/phút**, **300.000 token/phút** và **5 request đồng thời**.
- Gateway trả `429` khi vượt bất kỳ hạn mức nào. Thời gian chờ và thử lại tính vào thời hạn task. BTC không chạy lại task do lỗi gateway (`429`, `5xx`, mất kết nối) hoặc hết giờ.
- Điểm hiệu quả token chỉ tính token từ phản hồi thành công.

## 7. Đóng gói và tự kiểm

Trên Windows, chạy các lệnh đóng gói trong terminal WSL (Ubuntu). Ví dụ dùng tên image `harness:v1` và điểm vào trong mục 3.

```bash
docker build --platform linux/amd64 -t harness:v1 .

docker run --rm --network none --read-only --user 65534:65534 \
  --tmpfs /tmp:size=1g --tmpfs /work:size=1g -e HOME=/work \
  --cap-drop ALL --security-opt no-new-privileges --memory 4g --cpus 2 \
  -e LITELLM_LOCAL_MODEL_COST_MAP=True --entrypoint python harness:v1 -c '
import importlib
import importlib.metadata
import platform

from harbor.agents.base import BaseAgent

module_name, class_name = "personal_harness.minimal_harness:MinimalAgent".split(":")
agent_class = getattr(importlib.import_module(module_name), class_name)
assert issubclass(agent_class, BaseAgent)
print("OK", platform.python_version(), "harbor", importlib.metadata.version("harbor"))
'
docker image inspect -f '{{.Architecture}} {{.Config.WorkingDir}}' harness:v1
```

Kết quả mong đợi là `OK 3.12.x harbor 0.27.0` và `amd64` kèm đường dẫn `WORKDIR`. Sau khi tạo `code.zip` theo mục 2, xuất image và tính SHA-256 của hai tệp.

```bash
docker save harness:v1 | gzip > image.tar.gz
sha256sum image.tar.gz code.zip
```

## 8. Tải lên Drive và nộp qua portal

1. Tải hai tệp lên Google Drive. Đặt từng tệp ở chế độ **Bất kỳ ai có đường liên kết** với quyền xem.
2. Điền liên kết trực tiếp tới từng tệp (dạng `https://drive.google.com/file/d/...`) và mã SHA-256 tương ứng trên portal.
3. Giữ nguyên hai tệp và quyền chia sẻ sau khi nộp. BTC kiểm tra mã SHA-256 đã điền.

## 9. Các trường hợp bài không được chấm

- BTC không tải được tệp hoặc mã SHA-256 không khớp.
- Thiếu hoặc sai định dạng `submission.json`, lớp agent không import được hoặc image không đáp ứng yêu cầu.
- Nếu mã trong ZIP và image khác nhau, BTC có thể không chấm bài.
- Vi phạm thể lệ, gồm dùng dịch vụ hoặc mô hình AI ngoài danh sách, ghi sẵn đáp án hoặc làm task GUI không qua màn hình. Nếu phát hiện sau khi chạy, đội bị gỡ khỏi bảng kết quả.
