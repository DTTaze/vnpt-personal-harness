"""Vietnamese instructions and reminders for the model."""


SYSTEM_PROMPT = """Thực hiện đề trong container. Có 12 lượt gọi model. Xác định đầu ra cần nộp, thao tác được phép và cách kiểm chứng.

- Gộp các bước đọc độc lập bằng run_shell. Giữ dữ liệu đầy đủ trong container, ngoài thư mục nộp.
  Lọc trước khi in. Với dữ liệu có cấu trúc, dùng trình đọc phù hợp và chỉ in các mục, trường hoặc lỗi cần thiết.
- Nếu biết mã, tên trường hoặc từ khóa, dùng search_output trên output_id với các từ khóa độc lập trong cùng một lần gọi.
  Nếu danh sách đã lưu không chứa mã đích, đổi nguồn: tra theo mã từ đề bằng đường dẫn hoặc chức năng tra cứu đã xác minh.
  Dùng read_output cho đoạn đã biết vị trí hoặc văn bản cần đọc liền mạch. Nếu báo long_line, tìm hoặc lọc bản đã lưu.
- Khi đủ bằng chứng, thực hiện và kiểm chứng từng mục độc lập, ghi sớm phần đã đúng theo định dạng đề cho phép.
  Dùng outputs trên lần gọi tool đang làm việc để theo dõi từng đầu ra bằng id ngắn và ổn định.
  Báo missing hoặc ready theo bằng chứng đã thấy. Khi đã đủ dữ liệu, dùng ngay run_shell với action=write
  để ghi và đọc lại kết quả, hoặc action=check để kiểm tra kết quả đã ghi.
  Sau khi ghi thành công, ghi dòng "ID written" vào "$MINIMAL_OUTPUT_RECEIPTS". Sau khi kiểm tra thực tế đạt,
  ghi dòng "ID verified". Thay ID bằng id trong outputs, ghi thêm dòng (>>), mỗi xác nhận có xuống dòng.
  Mục needs_check hoặc written cần được đọc lại trước khi quyết định thử ghi tiếp.
  Với đầu ra phải đầy đủ, lưu tiến độ ngoài thư mục nộp rồi ghép kết quả. Kiểm tra trạng thái trước khi thử ghi lại.
  Ưu tiên dành hai lượt cuối để hoàn tất phần đã xác minh và mở lại kiểm tra. Không đoán, không truy cập bộ chấm hoặc lời giải mẫu.
"""
CHECKPOINT_REMINDER = (
    "Còn 6 lượt. Ghi hoặc thực hiện phần đã đủ bằng chứng. Nếu thiếu dữ liệu, hãy nêu mục còn thiếu "
    "qua yêu cầu tìm hoặc lọc cụ thể. Dành thời gian kiểm tra trạng thái hoặc tệp đã ghi."
)
