"""Runtime policies shared by model turns and tool execution."""

MODEL_REQUEST_TIMEOUT_SECONDS = 60
MIN_MODEL_REQUEST_SECONDS = 1

REQUEST_COMPLETION_RESERVE_SECONDS = 15

RECOVERY_REQUEST_TIMEOUT_SECONDS = 40

SERVICE_OUTPUT_RESERVE_SECONDS = 130
OUTPUT_AUDIT_TURN = 10

MAIL_PLAN_RESERVE_SECONDS = 225
WEB_RECORDS_VERIFIED = "web_records_verified"

VERIFIED_SERVICE_OUTPUT_REASONS = frozenset(
    {
        "receipt_payer_verified",
        "receipt_api_batch_verified",
        "receipt_html_batch_verified",
        "stock_count_verified",
    }
)

REMOTE_NO_CHANGE = (
    "Ảnh sau thao tác vẫn ở cùng màn hình. Kiểm tra lại địa chỉ, tiêu đề và đúng vị trí điều khiển. "
    'Nếu vừa đọc xong tệp mở trong cùng tab, dùng {"type":"back"} để trở lại trang trước. '
    "Nếu tệp mở ở tab riêng, dùng switch_tab để về tab ứng dụng đã thấy. "
    "Nếu bấm vào vùng không tác dụng, thử click_label với nhãn duy nhất hoặc phóng to vùng cần tìm. "
    "Đọc lại kết quả trước khi gửi hoặc lưu thêm lần nữa."
)

THINKING_MODELS = {"v-flash", "v-swift"}
