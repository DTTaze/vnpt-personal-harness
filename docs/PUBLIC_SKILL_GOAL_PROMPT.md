# Prompt cải thiện Track 2 theo nhóm kỹ năng

Mỗi Goal mới chỉ cần thay dòng đầu bằng mã nhóm, dải mã hoặc tên mục trong [`docs/evaluation/PUBLIC_TASKS.md`](evaluation/PUBLIC_TASKS.md). Ví dụ `Goal — K10` chọn 2 task, còn `Goal — K10–K13` chọn cả mục Thao tác qua desktop ảo.

```text
Goal — <mã nhóm, dải mã hoặc tên mục trong docs/evaluation/PUBLIC_TASKS.md>

Trực tiếp cải thiện track2 và harness trong vnpt-personal-harness cho phạm vi ghi ở dòng Goal. Mục tiêu là mọi task thuộc phạm vi đó đạt 1 điểm local theo ground truth trên cùng phiên bản harness cuối. Hoàn tất và báo cáo Goal này để tôi mở Goal tiếp theo.

1. Đọc AGENTS.md, thể lệ Track 2, tài liệu LLM API nếu đụng điều phối model, README.md, docs/evaluation/BASELINE.md, docs/evaluation/EXPERIMENT.md và local_eval/README.md. Tra docs/evaluation/PUBLIC_TASKS.md để lấy đủ task ID và số lượng task của Goal. Kiểm tra yêu cầu, dữ liệu, đầu ra, ground truth và kết quả đã có. Tôn trọng các thay đổi đang có trong workspace.

2. Tái sử dụng track2 local và lặp --task để chọn đúng tập đang làm. Nếu task chưa được hỗ trợ, bổ sung bộ chấm trên host cho phạm vi này trước khi sửa harness. Kiểm thử đầu ra đúng, sai, tương đương theo đề và bị thiếu. Chỉ chấm 1 khi đủ bằng chứng về đầu ra, trạng thái và các ràng buộc liên quan. Dùng cùng ground truth và rubric cho baseline và final. Nếu phải sửa rubric, chấm lại cả hai bằng bản đã sửa.

3. Lấy baseline cho toàn bộ task của Goal trước khi đổi harness. Có thể chấm lại artifact từ job đã có nếu xác nhận đúng mã nguồn, cấu hình model, tùy chọn agent và đủ bằng chứng. Khi có nhiều task cần chạy, bắt đầu với -n 2 trong cùng job Harbor rồi điều chỉnh theo quota và kết quả đo. Mỗi task có container, đầu ra, log và trajectory riêng. Đặt timeout cho từng request và giới hạn backoff 429, retry theo ngân sách pha agent 600 giây mỗi task.

4. Với task chưa đạt, đọc trajectory và đối chiếu artifact để tìm nguyên nhân gốc. Cải thiện theo loại tác vụ, định dạng hoặc giao diện. Ưu tiên tạo đầu ra sớm và đọc lại trạng thái đã lưu. Trong từng vòng sửa, chỉ chạy lại task lỗi và biến thể trong Goal cần để kiểm tra bản sửa.
   - Với thay đổi dùng chung, xác định luồng nào chịu ảnh hưởng. Dùng unit test, kiểm thử tích hợp hoặc fixture để kiểm tra đúng hành vi vừa đổi.
   - Nếu còn rủi ro cụ thể chỉ xác minh được trên Harbor, chọn một task ngoài Goal từng đạt 1 và thực sự đi qua phần mã vừa sửa. Chỉ thêm ca thứ hai nếu nó kiểm tra một luồng khác có rủi ro rõ ràng. Giới hạn hồi quy ngoài Goal ở các ca đại diện này và ưu tiên chạy khi bản sửa đã ổn định.
   - Nếu ca đại diện tụt điểm, đọc trajectory để xác định nguyên nhân. Khi xác nhận bản sửa gây hồi quy, khắc phục rồi chạy lại các ca liên quan.

5. Dùng AsyncOpenAI qua gateway BTC, self.model_connection và VNPTAI_MODELS. Khi có giả thuyết cụ thể rằng model ảnh hưởng kết quả, đối chứng V Flash, V Swift và V Pro trên task đại diện trong Goal với cùng điều kiện. So điểm, thời gian, request, token, 429 và timeout. Tái sử dụng đối chứng có điều kiện tương đương. Chỉ đổi routing khi có bằng chứng cải thiện và ghi model cùng lý do lựa chọn hoặc chuyển đổi vào trajectory.

6. Giữ tương thích Harbor, ghi trajectory sau mỗi bước, giữ kín API key và tuân thủ phạm vi mạng. Không hard-code lời giải, task ID, tên task hay dữ liệu mẫu trong harness. Ground truth, bộ chấm local và kết quả đối chiếu chỉ dùng ở host. Giữ nguyên kit và các job đã chạy. Không đọc hay can thiệp grader chính thức.

7. Chốt khi 100% task trong Goal đạt 1 trên cùng mã nguồn, cấu hình model, tùy chọn agent, ground truth và rubric. Nếu gộp các lượt retry cùng cấu hình, giữ lịch sử lần thử và dùng track2 local score --latest-completed. Tiếp tục Evaluate → Analyze → Improve → Regression Test đến khi đạt mục tiêu hoặc xác định được trở ngại cụ thể kèm bằng chứng.

Ghi vào docs/evaluation/EXPERIMENT.md bảng điểm baseline/final từng task, tỷ lệ đạt, cải tiến và bằng chứng, kiểm tra hồi quy đã thực hiện, số liệu model/API/thời gian/concurrency, file đã đổi, lệnh tái lập và đường dẫn score.json. Nêu rõ phần tác động còn chưa xác minh và lý do nếu dùng lại kết quả đối chứng model. Thực hiện trọn vòng đánh giá ngay trong Goal này.
```
