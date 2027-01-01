# Đối chiếu mã nguồn với Clean Code

Nguồn đối chiếu là *Clean Code* của Robert C. Martin và các đồng tác giả, ấn bản 2008 do người dùng cung cấp. Các mã bên dưới theo thứ tự chương 17, trang in 286–314. Phạm vi gồm harness Python, chương trình chạy qua Harbor và bộ đánh giá local.

**Đã kiểm** nghĩa là có bằng chứng cho phạm vi ghi trong hàng. **Đã cải thiện** nghĩa là đã xử lý ít nhất một trường hợp và vẫn cần rà soát phần còn lại. **Còn mở** chỉ một mục cần kiểm tra hoặc sửa thêm. Mục đặc thù Java được đối chiếu với ngữ nghĩa Python thực tế.

## Bình luận và quy trình

| Mục | Tiêu chí | Tình trạng và bằng chứng |
| --- | --- | --- |
| C1 | Bình luận giữ lý do cần đọc tại chỗ | Còn mở. Kiểm tra các ghi chú về phiên bản và lịch sử trong chương trình gửi sang container. |
| C2 | Bình luận theo kịp hiện trạng | Đã cải thiện. README và tài liệu kiến trúc dùng chung lệnh kiểm thử mới. Cần rà soát chú thích gần các heuristic cũ. |
| C3 | Bình luận bổ sung thông tin | Đã cải thiện. `ToolRequest` và `RunDeadline` thể hiện cấu trúc trong mã. Cần đọc các chương trình nhúng để bỏ bình luận lặp lại từng dòng. |
| C4 | Bình luận viết rõ và chính xác | Đã đối chiếu các bình luận về sai lệch OCR, liên kết xuống dòng và ô phân bổ chứng từ với mã desktop tương ứng. Còn bình luận mô tả thời gian, phạm vi và điều kiện thử lại trong các luồng khác. |
| C5 | Xóa mã đã bị vô hiệu hóa bằng bình luận | Đã kiểm bằng Ruff ERA001 cho source, bộ đánh giá, test và 36 chương trình gửi sang container, gồm chương trình đọc web sau giải nén. Còn các đoạn lệnh được ghép từ tham số lúc chạy. |
| E1 | Dựng gói bằng một lệnh | Đã kiểm cho wheel Python bằng `uv build --wheel`. |
| E2 | Chạy toàn bộ kiểm thử cục bộ bằng một lệnh | Đã kiểm. `python scripts/verify_harness.py` chạy cả `tests/` và `local_eval/`, trả mã lỗi nếu một bộ thất bại. |

## Hàm

| Mục | Tiêu chí | Tình trạng và bằng chứng |
| --- | --- | --- |
| F1 | Giữ số đối số nhỏ | Đã cải thiện. `run_tool` nhận ngữ cảnh có kiểu, các hàm ghi đầu ra và đọc ghi web nhận `ToolRequest`. Dựng prompt nhận hồ sơ desktop hoặc tài liệu. `DeliveryEvidence` dùng bằng chứng do nó sở hữu và `copy_command` nhận ba đối tượng theo miền. |
| F2 | Trả kết quả hoặc giao thay đổi trạng thái cho đối tượng sở hữu | Đã cải thiện. `RunDeadline` đồng bộ deadline, `DeliveryEvidence` ghi nhận quyết định và `WebToolContext` lưu form đã quan sát. Hàm gom bằng chứng HTTP trả một kết quả mới cho người gọi. Bằng chứng log trả kế hoạch đã đối chiếu và các ghi nhận riêng, giữ nguyên dữ liệu đầu vào. |
| F3 | Tách hành vi được chọn bằng cờ | Đã cải thiện. `WebWriteGate` và `ShellCapture` biểu diễn các chế độ runtime. Công cụ sao chép, khôi phục từ chuỗi chỉ định và khôi phục từ bảng kê có hàm dựng schema riêng. Công cụ đọc hàng chọn giữa bảng nguồn và chỉ mục dựa trên nguồn đã quan sát. Cờ tải tệp vẫn là một phần schema công cụ. |
| F4 | Xóa hàm không còn người gọi | Đã cải thiện. Rà tham chiếu AST của 719 hàm cấp module, đối chiếu alias, phương thức và đoạn Python nhúng. Đã bỏ hàm bọc lấy kế hoạch nhận hàng vì các điểm gọi dùng trực tiếp hàm trả cả kế hoạch và lý do từ chối. `MinimalAgent.setup` là phương thức trừu tượng bắt buộc của Harbor. Tên dùng chung và lời gọi động vẫn cần kiểm theo từng nơi. |

## Thiết kế chung

| Mục | Tiêu chí | Tình trạng và bằng chứng |
| --- | --- | --- |
| G1 | Giảm trộn nhiều ngôn ngữ trong cùng tệp | Đã cải thiện. Chương trình dựng báo cáo JSON, nộp form, kiểm thư và ghi cây tệp nằm trong các module dành cho mã chạy trong container. Cần rà các chuỗi lệnh ghép tại thời điểm chạy. |
| G2 | Đáp ứng hành vi người gọi có thể dự đoán | Đã kiểm cho các ca ngữ cảnh công cụ, gồm đối số sai, chặn ghi và đọc khi đang chờ kế hoạch. Công cụ đọc trả lỗi có cấu trúc khi container trả JSON sai kiểu, hết thời gian hoặc dừng với mã lỗi. Công cụ tổng hợp log chỉ rõ trường sai trong kế hoạch và giữ bản đã xác minh nếu bản sửa bị từ chối. Cần kiểm các nhánh thất bại ở biên còn lại. |
| G3 | Kiểm thử đúng tại ranh giới | Đã cải thiện. Có ca dữ liệu sai trước khi thực thi container, giới hạn lượt gateway, duyệt file và chống gửi lại. Báo cáo coverage chỉ ra nhánh còn thiếu. |
| G4 | Giữ kiểm tra an toàn có hiệu lực | Đã kiểm cho thứ tự chặn ghi web và ngân sách deadline. Nhánh chia nhỏ lệnh Harbor dùng hạn chót ban đầu cho cả tải và chạy lệnh. Gateway giữ lượng token dự trù nếu số liệu sử dụng thiếu hoặc âm, và giữ thời gian chờ do gateway yêu cầu kể cả khi có token được trả lại. |
| G5 | Gom phần lặp có cùng trách nhiệm | Đã cải thiện. Đọc web lúc khởi tạo và trong lượt model dùng chung cách giới hạn tải hộp thư và ghi các lô đã đọc. Hai lượt ghi báo cáo duyệt dùng chung hàm thực thi với cùng yêu cầu đầu ra. |
| G6 | Đặt mã ở đúng mức trừu tượng | Đã cải thiện. Vòng chạy dùng `RunDeadline`, dispatcher dùng ngữ cảnh công cụ. Transport lưu kế hoạch và nộp form qua các chương trình container riêng. Công cụ đọc tách khai báo tham số, kiểm tra thao tác X11 và thực thi chương trình. |
| G7 | Giữ lớp cơ sở độc lập với lớp triển khai | Đã kiểm tại ranh giới Harbor. `MinimalAgent` hiện thực `BaseAgent`, còn điều phối nhận factory và môi trường qua tham số. |
| G8 | Chỉ công khai dữ liệu cần thiết | Đã cải thiện ở ngữ cảnh theo miền. Cần giảm số trường nghiệp vụ mà `RunState` phơi cho nhiều bước đọc ghi. |
| G9 | Loại bỏ đường mã không thể chạy | Đã cải thiện. Bỏ kiểm tra lặp `screen_decisions`. Đối chiếu các tên khai báo sau khi ghép chương trình đọc web, đọc tệp, lập chỉ mục cây, ghi cây và tạo bảng lương cho thấy không có hàm hoặc lớp bị khai báo đè trong năm chương trình này. Cần so khớp thêm luồng động với coverage. |
| G10 | Đặt khai báo và cách dùng gần nhau | Đã cải thiện. `RunDeadline` ở module chứa cách đồng bộ deadline. Cần rà hàm và biến liên quan trong các module xử lý dài. |
| G11 | Làm nhất quán các thao tác tương đương | Đã cải thiện. Các công cụ ghi đầu ra và web nhận cùng kiểu yêu cầu. Lượt đọc web theo URL, lượt mở hàng và khâu nạp trước đối soát dùng chung kiểm tra cấu trúc lô trang. Các cơ chế đọc biên nhận và chuẩn hóa lỗi vẫn cần đối chiếu. |
| G12 | Bỏ cấu trúc không mang giá trị | Đã cải thiện bằng cách bỏ nhánh lặp trong prompt desktop và bỏ trường `ToolState.proposed` chỉ dùng nội bộ trong hai bước phân tích đối số. Cần rà tiếp giá trị trung gian trong các module dài. |
| G13 | Tránh phụ thuộc giữa thành phần không cùng trách nhiệm | Đã cải thiện. Gateway và lập kế hoạch dùng API deadline ở một chỗ. Các công cụ web, desktop và ghi đầu ra nhập bộ kiểm schema dùng chung từ `tools.parameters`. Cần phân biệt các hằng số thực sự dùng chung giữa transport và công cụ đầu ra. |
| G14 | Đặt thao tác gần đối tượng mà nó dùng dữ liệu | Đã cải thiện. Đồng bộ và theo dõi deadline chuyển vào `RunDeadline`. `StockEvidence` lưu bản tính và chỉ ghi nhận điều chỉnh thuộc đúng kho và số biên bản. `LogPolicyEvidence` giữ mức log, lịch sửa đổi và phần mâu thuẫn để đối chiếu kế hoạch. Còn nhiều hàm đọc thẳng dictionary của workflow khác. |
| G15 | Gọi rõ thao tác thay vì truyền một giá trị để chọn | Đã cải thiện. Dispatcher tra hành vi theo tên công cụ. `submit_web` vẫn chọn giữa form và JSON nội bộ. |
| G16 | Để tên và cấu trúc nói rõ ý định | Đã cải thiện với `WebWriteGate.REPORT_REQUIRED`, `ToolRequest` và `elapsed_wall_seconds`. Còn heuristic chuỗi đa điều kiện cần tên mô tả ý định. |
| G17 | Giao trách nhiệm cho phần hiểu quy tắc | Đã cải thiện. Việc tính thư thuộc phạm vi kế hoạch nằm ở luồng ghi web. Các quyết định dùng lại chỉ mục, lấy bằng chứng thư và đọc bảng nguồn nằm trong phần đọc hàng web. Tra cứu bảng đã quan sát nằm cùng mã lưu nguồn và lịch sử bảng. |
| G18 | Dùng hàm module cho phép toán không cần sở hữu trạng thái | Đã cải thiện. Tạo, căn chỉnh và theo dõi deadline có một đối tượng sở hữu. Cần rà hàm chỉ nhận đối tượng để thao tác hầu hết trạng thái của nó. |
| G19 | Đặt tên cho giá trị trung gian quan trọng | Đã cải thiện với `latest_by_sender`, `stock_write_scope` và `usable_seconds`. Báo cáo log tách dữ liệu quy tắc theo ngày khỏi bằng chứng đã tổng hợp, với tên riêng cho giờ hoạt động, sự cố và bản ghi được miễn. Cần rà tiếp biểu thức dài trong các bộ tổng hợp chứng từ. |
| G20 | Đảm bảo tên phản ánh kết quả và tác dụng | Đã cải thiện ở `save_web_plan` và các thao tác deadline. Cần kiểm lời gọi có tên đọc nhưng tải tệp, lưu cache hoặc ghi bằng chứng. |
| G21 | Diễn đạt và kiểm chứng thuật toán | Đã kiểm thứ tự cổng ghi web, kế hoạch workbook, các ngưỡng bảng lương và lựa chọn lớp archive. Báo cáo log đổi sang ngày địa phương rồi áp bàn giao, ghi nhận giờ hoạt động và mới xét mức lỗi, chuỗi loại trừ và giờ miễn. Đối soát kho có ca kiểm biến động trong khoảng sau ngày chốt đến hết ngày lấy số tồn, quy ngược phiếu nhập và xuất, áp định mức và xác minh chênh lệch sau ghi. |
| G22 | Khai báo phụ thuộc dùng để quyết định | Đã cải thiện. Bước chọn công cụ cây tệp nhận chỉ mục và tài liệu đã đọc qua `TreeIndexEvidence`. Lệnh ghi dùng đích đã kiểm, chỉ mục nguồn và kế hoạch có thông tin bản sửa. Dữ liệu dict lồng sâu ở các miền khác vẫn có hợp đồng ngầm. |
| G23 | Dùng bảng điều phối hoặc đa hình khi tập hành vi mở rộng | Đã cải thiện. `_HANDLERS` ánh xạ công cụ sang hàm. Thứ tự ưu tiên cổng ghi vẫn thể hiện bằng điều kiện tuần tự có kiểm thử riêng. |
| G24 | Giữ quy ước mã nhất quán | Đã kiểm bằng Ruff cho harness và script kiểm thử. Cần rà quy ước tên và chú thích của chương trình nhúng cùng `local_eval/`. |
| G25 | Đặt tên cho giới hạn mang ý nghĩa nghiệp vụ | Đã cải thiện. Bước chọn công cụ và cấp hạn mức gateway dùng chung thời gian dự phòng cho mỗi yêu cầu model. Luồng thử lại đặt tên riêng cho thời gian dự phòng, mặc định khi gặp 429 và mặc định khi gặp lỗi tạm thời. |
| G26 | Chọn kiểu và phép so sánh đủ chính xác | Đã kiểm ngưỡng UTF-8 của lệnh gửi web, số nguyên và phân số trong đối soát kho, cùng phép làm tròn bảng lương. Mốc chốt phiên bản được kiểm đúng định dạng và so sánh dưới dạng ngày lịch, kể cả ngày nhuận. Báo cáo log so giờ bàn giao theo kiểu thời gian, từ chối hai đích khác nhau tại cùng một mốc và từ chối giờ miễn ngoài 0–23. Cần rà các quy tắc số tiền và ngày trong các luồng khác. |
| G27 | Thể hiện quy tắc bằng cấu trúc | Đã cải thiện. Deadline là phần bắt buộc của `RunState`. `TreeDestination` kiểm tra cả hai đường dẫn khi khởi tạo. `ArchiveManifest` dùng trường có tên và chỉ chuyển sang mảng khi dựng lệnh cho container. |
| G28 | Đặt tên cho điều kiện nghiệp vụ | Đã cải thiện với `is_web_write_attempt`, `has_single_json_report`, điều kiện kiểm đầu ra và điều kiện đã có đủ bằng chứng để đối soát. Còn các biểu thức dài ở cấp thực thi công cụ. |
| G29 | Ưu tiên biểu đạt điều kiện thuận | Đã cải thiện. Nhánh đọc lại dịch vụ khi model dừng gọi tên điều kiện về báo cáo và thời gian còn lại. Luồng cây tệp gọi tên giai đoạn chọn phiên bản, lịch ghi lần đầu và khoảng thời gian dành cho đọc lại. Cần rà tiếp điều kiện ghi web. |
| G30 | Mỗi hàm có một trách nhiệm rõ | Đã cải thiện. Gateway tách cấp hạn mức, dựng yêu cầu, thực thi và xử lý phản hồi. Workbook tách nhận diện nguồn khỏi việc soạn hướng dẫn. Luồng cây tệp tách chuẩn bị bản sao, công bố, đọc lại và phục hồi bản trước. Chính sách lượt ghi và hướng dẫn đối chiếu cây tệp nằm trong miền cây tệp. Đọc web tách chọn nguồn, kiểm tham số, thực thi container và kiểm kết quả. Liên kết tệp đính kèm có mô-đun riêng với các bước OCR, lọc dữ liệu và lưu chỉ mục. Đối soát kho tách nhận diện trang, thu thập dữ liệu, kiểm chi tiết phiếu và nộp điều chỉnh. |
| G31 | Thể hiện thứ tự qua phụ thuộc dữ liệu | Đã cải thiện. Bộ hạn mức gateway dùng bản ghi cấp hạn mức bất biến để cập nhật đúng yêu cầu, rồi báo cho các lượt đang chờ khi có thêm dung lượng. Bước lập kế hoạch đọc hạn chót ngay từ timeout đang hiệu lực. Vòng đời agent đóng các tài nguyên bất đồng bộ trước bước ghi trajectory cuối. Desktop dùng thao tác thư đã xác định để quyết định khi nào quay về danh sách phiếu. Kiểm tra công cụ bắt buộc dùng danh sách sau khi áp schema báo cáo. Bộ chọn và bộ thực thi dùng cùng quy tắc xác định công cụ ghi cây. Bảng lương đọc lại workbook đã tính trước khi thay tệp đích, và chỉ kết thúc lượt khi có kiểm tra thành công cho đường dẫn đích. Các bước nghiệp vụ vẫn truyền trạng thái qua thay đổi trên `RunState`. |
| G32 | Giữ mỗi cấu trúc có mục đích riêng | Đã cải thiện. `DocumentEvidence` nằm cùng phần xử lý tài liệu. Bằng chứng xác nhận trên ứng dụng nằm trong miền web hoặc desktop. Cần rà các dataclass giữ nhiều trạng thái thay đổi cùng lúc. |
| G33 | Tập trung quyết định ở ranh giới | Đã cải thiện. Lệnh submit web kiểm origin trước khi gọi Harbor. Công cụ đọc tệp kiểm schema trước khi gọi container và kiểm kiểu đối tượng khi nhận kết quả. Đọc hàng web kiểm cùng schema trước khi dùng lại yêu cầu đã lưu hoặc đọc bảng nguồn. Kế hoạch log được kiểm sau khi áp bằng chứng và trước khi dựng lệnh ghi. X11 dùng chung phép kiểm điểm thuộc vùng có biên phải và biên dưới loại trừ. Cần đối chiếu các ranh giới của công cụ ghi và kiểm tệp đích. |
| G34 | Sắp hàm từ mục tiêu đến chi tiết phục vụ | Đã cải thiện. Điểm vào runtime đứng trước các hàm xử lý cụ thể. Hướng dẫn lượt cây tệp trình bày thứ tự chọn công cụ, đối chiếu báo cáo trùng và đọc lại cấu hình trước phần chi tiết. Kiểm tra tham số X11 đi từ kiểm tra thao tác và chuẩn bị lô quyết định đến điều kiện của từng thao tác. Các tệp chương trình dài vẫn cần rà thứ tự. |
| G35 | Cấu hình ở lớp điều phối | Đã cải thiện. `MinimalAgent` truyền thời gian sử dụng được cho `RunDeadline`. Cần phân biệt giới hạn giao thức với tùy chọn khi điều phối. |
| G36 | Hạn chế truy cập xuyên nhiều tầng trạng thái | Đã cải thiện khi gateway thao tác qua `RunDeadline` và điều phối giao hàng gọi hành vi trên `DeliveryEvidence`. Việc làm mới bộ nhớ đệm nhận bằng chứng web và yêu cầu sắp chạy. Các dict quan sát còn cần ranh giới rõ hơn. |

## Các mục từ ví dụ Java

| Mục | Tiêu chí | Tình trạng và bằng chứng |
| --- | --- | --- |
| J1 | Quản lý phạm vi import | Đặc thù Java. Python dùng import tường minh vì wildcard có thể đưa tên không mong muốn vào module và che khuất phụ thuộc. |
| J2 | Tránh kế thừa chỉ để lấy hằng số | Đã kiểm trong phần sửa. Kiểu và module công bố hằng số theo trách nhiệm. Java constant interface nằm ngoài phạm vi của Python. |
| J3 | Biểu diễn tập giá trị hữu hạn bằng enum | Đã cải thiện. `WebWriteGate` quản lý trạng thái cổng ghi, còn `ShellCapture` mô tả loại bằng chứng. Cần rà các trạng thái khác được lưu bằng chuỗi tự do. |

## Đặt tên

| Mục | Tiêu chí | Tình trạng và bằng chứng |
| --- | --- | --- |
| N1 | Tên mô tả mục đích | Đã cải thiện qua `OutputToolContext`, `WebWriteGate` và `elapsed_wall_seconds`. |
| N2 | Tên khớp mức trừu tượng | Đã cải thiện. Dispatcher dùng yêu cầu công cụ, transport dùng nguồn, biên nhận và kế hoạch. |
| N3 | Dùng từ vựng quen thuộc của miền | Đã cải thiện ở deadline, output path và web form. Cần đối chiếu từ vựng về batch, evidence và receipt giữa các workflow. |
| N4 | Tên phân biệt những khái niệm gần nhau | Đã cải thiện ở `wall_deadline`, đồng hồ vòng lặp và thời gian đã qua. Cần rà các biến chung chung như `result` ở hàm dài. |
| N5 | Độ dài tên tương xứng với phạm vi | Còn mở. Tập trung vào biến ngắn dùng qua nhiều nhánh và tên dài chỉ dùng trong biểu thức đơn giản. |
| N6 | Tránh mã hóa kiểu trong tên | Đã kiểm trong kiểu mới. Type annotation biểu diễn kiểu, tên mô tả miền và đơn vị khi có ý nghĩa. |
| N7 | Thể hiện tác dụng phụ đáng kể | Đã cải thiện với tên `save_web_plan` và `synchronize`. Cần rà các hàm đọc có lưu cache, download hoặc cập nhật trạng thái. |

## Kiểm thử

| Mục | Tiêu chí | Tình trạng và bằng chứng |
| --- | --- | --- |
| T1 | Bao phủ hành vi có nguy cơ sai | Đã cải thiện bằng ca hồi quy về phạm vi ghi, chọn ảnh, kiểm tra công nợ và hoàn tất báo cáo. Ca chọn công cụ kiểm thứ tự khi nhiều nhánh cùng đủ điều kiện, mức dự phòng cuối lượt, tính hợp lệ của công cụ bắt buộc và dấu vết thao tác desktop. |
| T2 | Dùng công cụ đo bao phủ | Đã kiểm. `--coverage` đo câu lệnh và nhánh Python phía host. Nội dung thực thi từ chuỗi trong container được kiểm bằng ca riêng và cần cơ chế đo riêng. |
| T3 | Kiểm cả trường hợp đơn giản | Đã kiểm cho JSON sai kiểu, tên tùy chọn sai và lỗi đưa hai cách cấu hình cùng lúc. |
| T4 | Để test thể hiện hành vi chưa rõ | Đã rà các lệnh bỏ qua hoặc đánh dấu lỗi kỳ vọng trong hai bộ kiểm thử. Điều kiện duy nhất được tìm thấy yêu cầu `openpyxl` để chạy ca tạo workbook thật. Hai ca này đã chạy trong bộ kiểm thử WSL. Cần xác định tiếp hợp đồng ở các nhánh khôi phục hoặc gửi lại chưa có ca. |
| T5 | Kiểm điều kiện sát biên | Đã cải thiện. Ca gateway kiểm từ chối cấp hạn mức, mức suy luận tại mốc 100 giây, thử lại sát deadline và các dạng `Retry-After`. Ca cây tệp mô phỏng báo cáo ở hệ thống tệp khác, kiểm ngày chốt rỗng, sai ngày, ngày nhuận và ngày sớm hơn. Các ca mới kiểm phép ghi ở lượt 5 và 6, cùng đọc lại khi còn 45 và 46 giây. |
| T6 | Kiểm các trường hợp gần lỗi vừa phát hiện | Đã kiểm cho cổng ghi có đồng thời hai yêu cầu, cho phép đọc khi cổng đóng và thứ tự yêu cầu đọc lại trước khi kiểm phạm vi nút X11. Khi mọi người gửi đã được tính đến, ca kế hoạch thư loại tham chiếu cũ và vẫn chấp nhận mã nằm trong nhóm thư có cùng thời điểm mới nhất. |
| T7 | Dùng mẫu lỗi để chọn ca bổ sung | Đã cải thiện qua các ca timeout, gửi lại và kế hoạch thiếu bằng chứng. Các ca phản hồi sai cấu trúc của công cụ đọc tệp dẫn đến kiểm tra tương tự cho lượt đọc web và khâu nạp trước. Nhánh chia nhỏ lệnh có ca hủy khi đang tải, hết giờ trước khi chạy, cùng lỗi hoặc hết giờ khi dọn dẹp. |
| T8 | Dùng mức bao phủ để tìm đường ít được kiểm | Đã cải thiện. Báo cáo dẫn đến các ca kiểm thêm cho điều phối gateway, lựa chọn công cụ, kế hoạch workbook, xử lý bảng lương và đối soát kho. Đã đo riêng chương trình nhúng đọc bảng kê, khôi phục archive, kiểm chi tiết phiếu kho và báo cáo log. Phần ghi báo cáo log đạt 93% sau khi kiểm các nhánh phục hồi do đọc lại thất bại. Hướng dẫn lượt cây tệp đạt 53%. |
| T9 | Giữ vòng lặp kiểm thử nhanh | Đã cải thiện với một lệnh, cả hai bộ chạy bằng fixture và môi trường mô phỏng. Bộ đánh giá local có các ca sinh tiến trình riêng cần đo riêng nếu chậm thêm. |

## Các chương ngoài danh mục

| Chương | Đối chiếu bổ sung |
| --- | --- |
| 2–5 | Tên, hàm, bình luận và định dạng được phản ánh ở các mục N, F, C và G10/G24. |
| 6 | Kiểu ngữ cảnh giữ dữ liệu của một lời gọi. Đối tượng deadline chịu trách nhiệm đồng bộ thời gian. Các dict trạng thái lồng sâu vẫn cần ranh giới rõ hơn. |
| 7–8 | Bộ điều phối xác thực lời gọi trước khi tác động lên container và chuyển lỗi thông dụng thành kết quả có cấu trúc. Gateway và công cụ dùng API bên ngoài qua các module riêng. Cần rà các fallback xử lý lỗi và kiểm thử hợp đồng của từng biên. |
| 9 | Các fixture cục bộ chạy độc lập với gateway thật. Các hành vi thiếu test được theo dõi ở T1–T9. Trình tự viết test và mã trong lịch sử nằm ngoài phép kiểm mã nguồn hiện tại. |
| 10–12 | Trách nhiệm chia theo vòng đời, gateway, công cụ và miền nghiệp vụ. `run_agent` nhận factory, còn `MinimalAgent` kết nối với Harbor. Các mục G5, G8, G30 và G31 theo dõi phần thiết kế còn mở. |
| 13 và phụ lục A | `RunDeadline` sở hữu bộ theo dõi đồng hồ tường trong cả lúc mở và đóng client gateway. Vòng chạy ghi trajectory cuối khi hết giờ, lỗi công cụ hoặc bị hủy lại trong lúc đóng. Nhánh chia nhỏ lệnh giữ đường dẫn tạm riêng cho mỗi yêu cầu và thử dọn có thời hạn khi bị hủy. Gateway dùng một bộ hạn mức cho mỗi key và endpoint trong cùng vòng lặp sự kiện. Lượt chờ tự rời danh sách khi được đánh thức, hết hạn hoặc bị hủy. Nhóm OCR tệp đính kèm dừng tác vụ còn chạy khi hết giờ, khi bị hủy hoặc khi một ảnh gặp lỗi bất ngờ. Hết giờ OCR vẫn giữ kết quả hợp lệ đã hoàn tất cho bước liên kết. |
| 14–16 | Các chương minh họa refactor từng bước. Kiểm thử hồi quy, wheel và so sánh schema cùng nội dung chương trình gửi container dùng để kiểm tra các thay đổi trong repo này. |

## Kết quả đã đo

- Phía host hiện có 48 hàm nhận hơn ba tham số có tên, so với 61 ở mốc ban đầu. Phép đo AST tính cả hàm lồng nhau, tham số chỉ truyền theo vị trí và tham số chỉ truyền theo tên, đồng thời bỏ `self` và `cls`.
- `python scripts/verify_harness.py --coverage` chạy đạt 666 ca harness và 58 ca đánh giá local. Mức bao phủ kết hợp câu lệnh và nhánh phía host đạt 82%. Đối chiếu bằng chứng log đạt 96% và kiểm kế hoạch log đạt 88%. Mô-đun deadline đạt 100% và vòng chạy agent đạt 96%. Bộ hạn mức gateway đạt 95% và phần thực thi lệnh Harbor đạt 94%. Phần đọc trang web đạt 81%, đọc hàng web đạt 92% và lập chỉ mục tệp đính kèm đạt 87%. Phần thực thi công cụ đọc tệp đạt 88%, kiểm tham số chung đạt 92% và chuẩn bị thao tác X11 đạt 85%. Mô-đun chính sách lượt cây tệp đạt 84% và mô-đun hướng dẫn đạt 53%.
- Đối chiếu với bản trước refactor xác nhận 27 schema công cụ và 31 mục chương trình giống nhau. Đã kiểm riêng các chương trình bảng lương, lập chỉ mục cây, ghi cây và chương trình đọc web kèm bản nén. Prompt khớp trong 32 tổ hợp tài liệu và cây tệp, cùng 8.192 tổ hợp tùy chọn desktop.
- So sánh với bản trước khi tách luồng giao hàng và cây tệp cho kết quả giống nhau trong 384 ca dựng lệnh giao hàng và 32 ca dựng lệnh cây tệp.
- So sánh với bản trước khi tách luồng gửi web cho kết quả, bằng chứng lưu trong phiên và lệnh gửi Harbor giống nhau trong 480 ca form và JSON mô phỏng.
- So sánh 128 ca kế hoạch web với bản trước khi tách cho cùng phản hồi và lệnh gửi Harbor. Hàm điều phối `read_initial_sources` giảm từ 395 xuống 37 dòng và `save_web_plan` giảm từ 210 xuống 8 dòng.
- So sánh 280 ca desktop và vùng ảnh với bản trước khi tách cho cùng lệnh, bản ghi và trạng thái kiểm tra. Hàm `prepare_desktop_action` giảm từ 347 xuống 12 dòng. Hàm `prepare_tool_request` giảm từ 134 xuống 37 dòng.
- So sánh 128 ca chuẩn bị cây tệp và 9 schema công cụ ghi cho cùng kết quả với bản trước. Hàm điều phối `prepare_tree_sources` giảm từ 330 xuống 8 dòng.
- So sánh 3.600 ca lập kế hoạch lượt cho cùng quyết định, số lần đọc đồng hồ và thứ tự kiểm tra đầu ra. Hàm `plan_turn` giảm từ 284 xuống 36 dòng.
- Đối chiếu 48 ca khởi tạo desktop và 1.296 ca lập kế hoạch đọc ảnh cho kết quả giống bản trước. Các hàm điều phối `prepare_desktop_sources` và `plan_visual_review` giảm lần lượt từ 273 xuống 10 dòng và từ 110 xuống 17 dòng.
- Đối chiếu 224 ca hoàn tất báo cáo cho cùng lệnh ghi, mốc thời gian, kiểm tra đầu ra và dữ liệu trajectory.
- Chạy 10 ca quan sát desktop trên cả hai phiên bản. Chín ca cho cùng kết quả. Ca xác nhận cuối lượt tái hiện lỗi ghi đè kết nối gateway trên phiên bản cũ và đạt ở phiên bản mới. Chương trình ghi báo cáo tạm giữ nguyên từng byte trong ba ca đối chiếu.
- Đối chiếu phiên bản trước và sau khi tách quan sát nghiệp vụ bằng 768 ca công nợ, 256 ca thư và 576 ca báo giá. Các ca cho cùng lệnh gửi Harbor, số lần đọc đồng hồ, kết quả công cụ và bằng chứng lưu trong phiên.
- Đối chiếu 256 ca workbook, 384 ca đối soát và 768 ca lô nhập HTML cho cùng lệnh Harbor, phản hồi và các lần ghi trajectory. Đã tái hiện và sửa trường hợp lời gọi phía sau thiếu phản hồi khi lượt dừng sớm.
- Đối chiếu 2.048 ca quan sát ảnh và 1.920 ca xử lý bản chép cho cùng lệnh gửi công cụ và bằng chứng. Đã tái hiện và sửa hai nhánh từng chấp nhận bản chép ghi nhiều số phiếu mâu thuẫn khi đối chiếu tên và lý do nộp.
- Đối chiếu 256 ca quan sát tồn kho, 256 ca xác nhận phiếu nhập, 960 ca đọc web và 768 ca ghi nhận đầu ra. Các ca cho cùng lệnh gửi công cụ, số lần kiểm đồng hồ, kết quả và bằng chứng lưu trong phiên. Sáu ca dựng chương trình ghi báo cáo duyệt khớp từng byte.
- Đối chiếu 480 ca ghi JSON và 864 ca ghi workbook cho cùng lệnh, phản hồi và trạng thái yêu cầu đầu ra. Kiểm thử trên workbook thật xác nhận phạm vi hợp lệ được lưu, còn chỉnh sửa vùng bị bảo vệ giữ tệp đã xác minh nguyên từng byte.
- Đối chiếu 384 ca phục hồi phản hồi và 2.560 ca phản hồi không gọi công cụ cho cùng quyết định, trạng thái và số lần đọc đồng hồ. Ca kiểm tra đầu ra rỗng tái hiện lỗi chuyển sớm sang đối soát web ở bản trước.
- Đối chiếu 2.304 ca gateway cho cùng quyết định, lệnh gửi model, số lần đọc đồng hồ và số liệu lưu trong phiên. Đã kiểm riêng trường hợp `Retry-After` theo dạng ngày HTTP cũ được đọc theo UTC.
- Đối chiếu 2.072 yêu cầu chọn công cụ cho cùng thứ tự schema, prompt, giới hạn yêu cầu, công cụ bắt buộc và trạng thái theo dõi. Chín ca hồi quy riêng đạt trên cả hai phiên bản.
- Đối chiếu 4.608 ca workbook cho cùng danh sách đọc nguồn, phạm vi chỉnh sửa và kế hoạch ghi. Prompt khớp từng byte và năm ca hồi quy riêng đạt trên cả hai phiên bản.
- Đối chiếu 384 cấu hình gọi bảng lương và 48 workbook đã lưu cho cùng quyết định, tham số và giá trị ô. Ba ca hồi quy tái hiện việc chấp nhận quy chế thiếu số trang, kết thúc sớm khi chưa có kiểm tra đích và mã văn bản bắt đầu bằng dấu bằng bị diễn giải thành công thức.
- Đối chiếu 288 bảng kê và 768 yêu cầu chọn chuỗi cho cùng kết quả với bản trước trên dữ liệu hợp lệ. Các ca riêng kiểm việc loại bảng kê thiếu hoặc trùng dữ liệu và nhận đuôi archive viết hoa. Ca ghi tệp TAR xác nhận báo cáo và cây đầu ra đã kiểm vẫn giữ nguyên khi gặp nhánh cạnh tranh. Phép đo riêng trên bảy ca archive đạt 93% cho phần đọc bảng kê và 73% cho phần chọn, áp lớp.
- Đối chiếu 128 luồng thu thập dữ liệu kho cho cùng lệnh, thứ tự đọc đồng hồ, các bước trajectory và trạng thái lưu. Kết quả lưu của 24 ca quy ngược tồn khớp từng byte. Các ca hồi quy kiểm phiếu sai loại có số lượng âm hoặc bằng không, số tồn thay đổi trước khi gửi, bản xem trước sai mức điều chỉnh và việc đọc lại sau khi gửi. Phép đo riêng trên chín ca kho đạt 72% cho phần kiểm chi tiết và 47% cho phần xác nhận điều chỉnh.
- Đối chiếu 192 cấu hình kế hoạch thư cho 174 quyết định giống bản trước và 18 cấu hình bị từ chối vì trỏ đến thư cũ. Lệnh kiểm thư đã đọc và chương trình nộp form web khớp từng byte với bản trước.
- Đối chiếu 256 lời gọi công cụ cho 248 kết quả giống bản trước. Tám lời gọi bị từ chối giữ được dữ liệu web đã đọc. Cả 256 ca đọc lại báo cáo khớp về quyết định và lần đọc đồng hồ. Giới hạn ảnh có ca kiểm số ảnh độc lập với số chú thích. Chương trình đọc web chỉ mất hàm bọc nhận hàng không còn dùng trong lần sửa này.
- Đối chiếu 80 ca ghi cây tệp cho cùng dữ liệu, báo cáo và thông báo xác minh. 200 ca quyết định sửa mốc chốt ngày hợp lệ khớp với bản trước. Các ca hồi quy kiểm việc tạo báo cáo tạm cạnh đích, dọn bản sao khi ghi thành công, phục hồi cây khi ghi lỗi và giữ bản sao báo cáo khi phục hồi bị lỗi. Đo riêng phần công bố cây tệp trên các ca hồi quy đạt 76%.
- Đối chiếu 64.512 tổ hợp lịch ghi cây tệp cho cùng quyết định. Trong 2.688 tổ hợp hướng dẫn, 768 tổ hợp thay đổi lời nhắc để dùng công cụ được phép. Tất cả giữ nguyên danh sách công cụ, thứ tự đọc lại và dữ liệu trajectory. Cả 27 schema và 36 mục chương trình gửi container khớp với commit liền trước.
- Đối chiếu 3.456 lời gọi màn hình, 1.296 lô quyết định và 124 lời gọi đọc tệp cho cùng phản hồi và lệnh gửi Harbor. Hai ca hồi quy kiểm phản hồi JSON sai kiểu và phân biệt hết thời gian với lỗi thực thi. `tools/files.py` giảm từ 620 xuống 118 dòng. Cả 27 schema và 36 mục chương trình gửi container khớp với commit liền trước.
- Đối chiếu 1.458 lượt đọc URL, 3.840 lượt đọc bảng, 720 lượt chọn từ chỉ mục đã lưu và 8 trường hợp lỗi thực thi. Phản hồi và lệnh gửi Harbor khớp với bản trước. Các ca hồi quy kiểm kiểu tham số khi khớp yêu cầu đã lưu, đường dẫn khi nhận diện bảng thư, lô trang thiếu trường và kết quả nạp trước có lẫn mục sai kiểu. Cả 27 schema và 36 mục chương trình gửi container khớp với commit liền trước.
- Năm ca hồi quy xác nhận tải lệnh theo thời gian còn lại, dọn tệp khi hủy hoặc chạy lỗi và giữ lỗi gốc khi dọn lỗi hoặc hết giờ. Chạy Bash trên WSL xác nhận giữ nguyên nội dung Unicode và mã thoát, đồng thời dọn cả hai tệp tạm trong các ca thành công, thoát lỗi, lỗi giải mã và hủy khi tải. Giao diện Harbor được mô phỏng trong các ca này.
- Đối chiếu 28.800 lượt xét hạn mức với bản trước trên cấu hình model cố định, gồm cập nhật lượng token đã dùng. Thử 140 lượt chờ đồng thời xác nhận trần 20 yêu cầu và vòng lặp được giải phóng sau khi lượt chờ bị hủy hoặc hết hạn. Sáu ca hồi quy kiểm cấu hình model bổ sung, thông báo có thêm dung lượng, hủy một lượt giữa nhiều lượt chờ, giữ `Retry-After`, số liệu dùng thiếu hoặc âm và hết hạn khi đang chờ.
- Đối chiếu 135 tình huống vòng đời agent cho cùng thứ tự xử lý và trajectory, gồm kết thúc lượt, dừng khi chuẩn bị nguồn và lỗi riêng của thao tác. Bốn ca kiểm deadline bao gồm hạn chót đổi trong phiên, hết thời gian khi client đang mở, giữ lỗi timeout riêng của công cụ và ghi trajectory khi tác vụ bị hủy lần thứ hai trong lúc dọn dẹp.
- Năm ca hồi quy kiểm khi ảnh hết giờ, lỗi I/O, dữ liệu OCR sai kiểu, hủy lô và lỗi bất ngờ từ tác vụ con. Các ca xác nhận chỉ mục vẫn giữ kết quả đã hoàn tất khi một ảnh lỗi đọc hoặc hết giờ, và bước ghi chỉ mục dừng khi lô bị hủy. Đối chiếu 288 tổ hợp hợp lệ và lỗi đã được xử lý trước đây cho cùng lệnh gửi Harbor và cùng kết quả.
- Đối chiếu 8.640 báo cáo log và dữ liệu audit cho cùng kết quả trên kế hoạch hợp lệ. Sáu ca mới kiểm chuyển ngày, giờ bàn giao, hậu tố log viết hoa, biên khoảng trống và việc giữ báo cáo cũ khi giờ bảo trì sai. Đo riêng mã gửi container đạt 88% ở lập chỉ mục log, 92% ở tổng hợp ngày và 62% ở ghi báo cáo. Wheel nạp được `MinimalAgent` và biên dịch được chương trình lập chỉ mục và ghi báo cáo log. Cả 27 schema công cụ và 35 mục chương trình ngoài phạm vi sửa khớp với bản trước.
- Hai ca kiểm ghi báo cáo mô phỏng đọc lại thất bại sau khi thay tệp. Nếu hoàn tác thành công, harness khôi phục báo cáo cũ hoặc xóa báo cáo mới. Nếu không thay lại được tệp cũ, harness giữ nguyên bản sao và đưa đường dẫn vào lỗi. Đối chiếu 32 lượt ghi thành công trong tiến trình riêng cho cùng nội dung JSON, stdout và trạng thái dọn tệp tạm. Bao phủ kết hợp câu lệnh và nhánh của chương trình ghi báo cáo tăng từ 62% lên 93%.
- Ba ca kiểm thực thi kế hoạch log xác nhận đối số sai bị từ chối trước khi gọi Harbor, bản đã xác minh vẫn có khi bản sửa thiếu trường, và mức độ, bí danh cùng giờ bảo trì lấy từ bằng chứng được áp dụng trước khi kiểm. Ca báo cáo chỉ có tổng số sự cố xác nhận không cần khai báo khóa cho hai danh sách không xuất. Đối chiếu 8.640 kế hoạch hợp lệ với bản trước cho cùng báo cáo và audit. Chạy lệnh sinh ra trên Bash với dữ liệu tạm xác nhận phân loại đúng tại mốc bàn giao và đọc lại JSON trên đĩa. Đo riêng phần tổng hợp log trong container đạt 98%.
- Đối chiếu 3.024 tổ hợp bảng bí danh và 320 tổ hợp phụ lục với bản trước cho cùng thay đổi kế hoạch trên các dạng đã hỗ trợ. Ca hồi quy kiểm tiêu đề Unicode dạng phân rã, dấu duyệt mâu thuẫn giữa hai ảnh, và dịch vụ có cả lệnh hủy lẫn lệnh gia hạn. Kế hoạch giữ nguyên lịch ở điểm tranh chấp và phản hồi nêu rõ nội dung cần đối chiếu.
- Wheel chứa 243 mô-đun Python, nạp được `MinimalAgent` và phần đọc hàng web. Các chương trình đọc trang, lấy bằng chứng thư và trình đọc web nén biên dịch được từ wheel.

Các mục còn mở cần được xác minh trước khi kết luận toàn bộ phạm vi đã tuân thủ. Điểm benchmark không nằm trong phép đo thay đổi cấu trúc lần này.
