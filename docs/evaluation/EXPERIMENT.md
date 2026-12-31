# Thử nghiệm harness

## 2026-12-30 · Chốt snapshot 0.360.0

Snapshot **0.360.0 đạt 89/100** trên đủ 100 task public. So với mốc v211-1228a, **63/69** ca giữ điểm, **19/24** ca từ 0 lên 1 và **7/7** ca observer đạt.

Lượt chấm dùng `ground-truth/public-web-100`, `-n 2`, `max_turns=24`, V Pro chuyên biệt và `gateway_retries=1`. K10 `s0102` được chạy bù trên cùng snapshot sau lỗi hạ tầng. SHA-256 của cây mã Python là `9527a1ae285b70fac596d9be3da9ca03016df9edac675656535fa495c00ea47a`. Báo cáo trên máy chấm nằm tại `.harness-runs/local/goal-v360-integrated100-after-infrastructure-retry/score.json`.

## Xử lý cây tệp và dữ liệu vận hành sau rebase

Harness 0.211.0 dùng luồng web, X11 và desktop của `main` tại `da90e11`, kết hợp công cụ Operations 0.76.0 cho bài xử lý tệp. Agent lập chỉ mục nguồn, đối chiếu quy tắc, ghi cây đích cùng báo cáo và đọc lại kết quả. K33 dùng chọn phiên bản và loại trạng thái hết hiệu lực. K34 kiểm độ phủ phân loại, kể cả bằng chứng từ ảnh. K35 xác minh SHA-256 và chuỗi bản sao lưu. K36 đối chiếu thay đổi với cây cấu hình thực tế và các tệp tùy chọn hiện diện. K37 chuẩn hóa log và áp quy chế bảo trì trước khi tổng hợp.

Baseline Operations 0.76.0 có ba lượt tuần tự độc lập đạt **17/17, 17/17 và 16/17**. Ca chưa đạt là K36 `s0101` ở lượt C. Bản tích hợp 0.211.0 chưa được chấm lại qua Harbor. [Ba lượt đo trước rebase](#2026-12-28--operations-0760-ba-lượt-độc-lập)

Sau rebase, 452 kiểm thử harness và 58 kiểm thử `local_eval` đạt trên Python 3.12 trong WSL. Danh mục public khớp với CLI ở 100 task thuộc 37 nhóm kỹ năng, gồm đủ 17 task K33–K37.

Lệnh đo cả nhóm bằng cùng cấu hình, chạy từ gốc repo trong môi trường Track 2.

```bash
python -B local_eval/track2 local run --group operations --single-pass -n 1 \
  --ak max_turns=24 --ak specialist_model=vnptai-hackathon-2026/v-pro \
  --ak gateway_retries=0 --name operations-v211-single
```

## 2026-12-28 · Operations 0.76.0, ba lượt độc lập

Mỗi lượt dùng một job riêng, 17 task, 17 trial, 17 trajectory, một lần mỗi task. Chạy tuần tự với `--group operations --single-pass -n 1 --ak max_turns=24 --ak specialist_model=vnptai-hackathon-2026/v-pro --ak gateway_retries=0`. Cả ba job có `max_retries=0`, `use_latest_completed_attempt=false`, cùng mã SHA-256 `a7af35a891007db7b022b1c0948df9fb1e760e3c1758cf6d1e679f100a19bf8d`.

| Job | Điểm riêng | Thời gian | Request LLM | Sai |
| --- | --- | --- | ---: | --- |
| [operations-v076a-single](../../.harness-runs/local/operations-v076a-single/score.json) | 17/17 | 24 phút 48 giây | 107 | Không |
| [operations-v076b-single](../../.harness-runs/local/operations-v076b-single/score.json) | 17/17 | 28 phút 50 giây | 127 | Không |
| [operations-v076c-single](../../.harness-runs/local/operations-v076c-single/score.json) | 16/17 | 22 phút 50 giây | 117 | K36 s0101 |

Hai lượt đạt trọn điểm. Ở lượt C, mô hình từ chối YC-102 do thiếu quyền trên app.json, dù tệp tùy chọn này vắng mặt trong danh sách cấu hình. A và B áp dụng thay đổi WORKERS=6 ở portal.env. C chỉ đổi PORT trong tệp đó, sai cả cây đầu ra và hai trường da_ap_dung, tu_choi. Không có lỗi API ở trial này. Giữ nguyên kết quả, không chạy bù.

0.76.0 dùng tín hiệu từ bản kê sao lưu, log đã parse và nội dung yêu cầu để chọn công cụ. Với một số trường hợp sao chép chưa rõ mục đích, mô hình chọn công cụ qua lời gọi hàm. Bỏ điều kiện kích hoạt dựa trên số khóa báo cáo. Cho phép ánh xạ một phần các chỉ số nhật ký, bổ sung trường và kiểm tra trùng khóa. 203 kiểm thử thuộc agent_runtime, operation_skills, tree_index và log_events đã đạt khi dùng thư mục tạm Windows thay /tmp trong tiến trình test. Các ca giả lập có đổi tên, cách diễn đạt và cấu trúc báo cáo. Ba lượt trên cùng bộ local chưa chứng minh khả năng tổng quát trên private test.

## 2026-12-28 · Operations 0.75.0 đạt 17/17 trong một lượt

[operations-v075-single](../../.harness-runs/local/operations-v075-single/score.json) chạy tuần tự trong 22 phút 50 giây. Một job, 17 task khác nhau, 17 trial và 17 trajectory. Mỗi task một lần, Harbor max_retries=0, cả 17 trajectory ghi gateway_retries=0, use_latest_completed_attempt=false. Đạt 4/4 dọn thư mục, 3/3 khôi phục sao lưu, 4/4 phân tích nhật ký, 3/3 rà soát dữ liệu cá nhân và 3/3 sửa cấu hình. Một lần đo chưa xác nhận độ ổn định qua nhiều lượt.

Sau khi nhập code main, bổ sung trích trạng thái bị cấm rõ ràng từ tài liệu tham chiếu và nhắc mô hình đọc cả phụ lục khi chọn phiên bản. K33 s0100 đã đạt, mô hình cũng tự đưa trạng thái cần loại vào kế hoạch nên chưa tách được tác động riêng của bộ trích.

Lệnh chạy với PYTHONPATH trỏ đến src và Python của môi trường kit (dùng tên job mới khi đo lại).

```powershell
python -B local_eval/track2 local run --group operations --single-pass -n 1 --ak max_turns=24 --ak specialist_model=vnptai-hackathon-2026/v-pro --ak gateway_retries=0 --name operations-v075-single
```

SHA-256 mã agent `40ae521493a107e3fddd36151fe2bb5b886396714ad3152ffecafa26d3a63d53`.

## 2026-12-28 · Lỗi API của public 0.74.0

Job `v074-1228b` chạy 100 task với hai luồng. Đối chiếu [trước resume](../../.harness-runs/public074/before-resume.csv) và [sau resume](../../.harness-runs/public074/after-resume.csv) với [danh mục kỹ năng](PUBLIC_TASKS.md). Có 6 task gặp lỗi API ban đầu, 5 còn ghi nhận lỗi trong bộ đóng gói. Đây là trạng thái thực thi, chưa có điểm từ cổng nộp bài.

| Kỹ năng | Nhóm local | Task | Lỗi ban đầu | Sau resume |
| --- | --- | --- | --- | --- |
| K01 Duyệt phiếu chi trên desktop | payments | d1.duyet-phieu-chi-gui.s0116 | HTTP 401 | Giữ nguyên |
| K07 Nhập kho theo phiếu giao | inventory | d1.nhap-kho-theo-giao-hang.s0106 | HTTP 401 | Giữ nguyên |
| K08 Đối chiếu và điều chỉnh tồn | inventory | d1.dieu-chinh-ton-kho.s0105 | APIConnectionError | Chỉ ghi trong trajectory |
| K26 Tổng hợp theo tháng | spreadsheets | d2.cong-theo-thang.s0100 | RateLimitError | Chỉ ghi trong trajectory |
| K29 Đọc hóa đơn và cộng theo cửa hàng | documents | d4.tong-theo-cua-hang.s0104 | APIConnectionError | Chạy bù, model_finished |
| K33 Chọn phiên bản và dọn thư mục | operations | d3.don-thu-muc-chung.s0100 | HTTP 401 | Giữ nguyên |

Kit chỉ nhận K29 để chạy bù. AuthenticationError nằm ngoài danh sách lỗi hạ tầng của kit. K08 và K26 không có exception ở Harbor. Hai ca dừng vì không lấy được ngân sách gateway trong thời gian còn lại (K07 s0112, K25 s0100) được tính riêng. Không ghi nhận timeout. Chỉ K33 nằm trong 17 task Operations. Lỗi xác thực của K33 trên public khác với lỗi chọn phiên bản trong lượt local 0.74.0.

## 2026-12-28 · Operations 0.74.0

Từng job độc lập dùng 17 task, chạy tuần tự, tối đa 24 lượt, V Pro bổ trợ, một trial mỗi task, tắt retry cả Harbor lẫn gateway. Mỗi dòng dưới đây lấy điểm riêng từ một job.

| Mã chạy | Kết quả | Task sai |
| --- | --- | --- |
| [0.73.0 lượt 3](../../.harness-runs/local/operations-v073c-single/score.json) | 15/17 | K34 s0105, K36 s0101 |
| [0.74.0 lần đầu](../../.harness-runs/local/operations-v074-single/score.json) | 15/17 | K34 s0105, K36 s0101 |
| [0.74.0 sau chỉnh sửa](../../.harness-runs/local/operations-v074b-single/score.json) | 16/17 | K33 s0100 |

K34 s0105 ở 0.73.0 lượt 3 ghi nhầm thư mục của DOCX rồi sửa bằng shell, bỏ sót nhãn của dòng tích trong ảnh. Lượt 2 sửa nhãn qua classify_tree sau khi đối chiếu điều kiện miễn trừ. Bản mới khớp tên tệp tương đối khi duy nhất ở cả hai phía, nhắc kiểm tra ảnh bị loại. Lần đo đầu 0.74.0 chỉ truyền root, gây KeyError rồi bỏ sót dữ liệu khi viết script. Bản sau kiểm tra tham số trước khi ghi và giới hạn công cụ ghi ở các bước đầu của phân loại trực tiếp.

K36 s0101 ở 0.73.0 lượt 3 từ chối phiếu do xét quyền trên tệp tùy chọn không có ở nguồn và tạo thêm tệp rỗng. Lượt đúng chỉ xét các tệp thực sự phải sửa. Bản mới đối chiếu nhiều điều khoản và phát hiện tệp dư sau khi ghi. Lần đo đầu 0.74.0 đã áp dụng đúng phiếu nhưng sửa cả listen của proxy. Bản sau cảnh báo khi listen và proxy_pass cùng đổi trong một tệp.

Job cuối chạy 25 phút 16 giây. Cả hai task trên đạt, ba task cấu hình đều có đối chiếu. K33 s0100 thiếu cụm loại dự thảo và chọn báo cáo ngày 26/02 thay vì 20/02 ở lượt đúng. Cả 17 task có điểm. SHA-256 mã trước tích hợp là `88f09876370de10161822fe1065babee0479d55b6c2708626e52732b48f002fd`. Có 172 test harness và 39 test local_eval đạt.

## Public Test 100 task

Đội ghi nhận **63,7/100 điểm** trên cổng Public Test cho batch `v066-1228a`, bộ đề `public-100`. Gói nộp dùng harness `0.66.0` tại commit `3a368e4`. Điểm này do đội cung cấp sau khi nộp và được ghi riêng với các phép đo local trên từng nhóm.

Batch có 100 task khác nhau, mỗi task một trial và một trajectory. Sau sự cố Docker trước khi agent khởi chạy, đội dùng `track2 batch resume` để tiếp tục cùng batch. Cấu hình chạy song song hai task, tối đa 24 lượt gọi model mỗi task, tắt retry ở Harbor và gateway. Một trial ghi nhận `RateLimitError`.

Tệp `batch_v066-1228a.zip` có dung lượng 19.293.546 byte. Đã kiểm tra 1.372 tệp theo manifest. SHA-256 của ZIP là `dc58be9beb0a94986919d8a589fcf4ce6dad2813422cf4d1661ada1f82c15e69`.

## 2026-12-28 · K33–K37 · Kiểm tra phạm vi khôi phục và các thay đổi cấu hình

Mỗi phiên bản dùng một job mới của nhóm operations, 17 task riêng biệt, mỗi task một trial, 24 lượt, V Pro bổ trợ, `--single-pass`, Harbor và gateway đều tắt retry. Cột so cấu hình đếm trajectory K36 có ghi kết quả đối chiếu với nguồn. Lỗi thực thi vẫn tính vào mẫu số 17. Không chọn lại kết quả từ job khác.

| Bản | Đạt | Song song | So cấu hình | Ca chưa đạt |
| --- | ---: | ---: | ---: | --- |
| [0.68.0](../../.harness-runs/local/operations-v068-single/score.json) | 14/17 | 2 | 2/3 | K34 s0106, K36 s0100, K36 s0102 lỗi 429 |
| [0.69.0](../../.harness-runs/local/operations-v069-single/score.json) | 14/17 | 1 | 3/3 | K33 s0100, K34 s0100, K36 s0102 |
| [0.70.0](../../.harness-runs/local/operations-v070-single/score.json) | 13/17 | 1 | 3/3 | K34 cả ba ca, K37 s0102 |
| [0.71.0](../../.harness-runs/local/operations-v071-single/score.json) | 15/17 | 1 | 3/3 | K33 s0102, K34 s0105 |
| [0.72.0](../../.harness-runs/local/operations-v072-single/score.json) | 16/17 | 1 | 2/3 | K37 s0102 |
| [0.73.0](../../.harness-runs/local/operations-v073-single/score.json) | 16/17 | 1 | 3/3 | K33 s0102 lỗi kết nối gateway ở yêu cầu đầu tiên |
| [0.73.0 lượt 2](../../.harness-runs/local/operations-v073b-single/score.json) | 16/17 | 1 | 3/3 | K34 s0106 gặp HTTP 500 từ gateway ở yêu cầu đầu tiên |

Trước lượt 2, V Swift và V Pro đều phản hồi yêu cầu kiểm tra kết nối. Job độc lập kéo dài 22 phút 35 giây, cùng mã nguồn 0.73.0 với lượt đầu. K33 s0102 đạt. Cả 16 task có điểm đều đạt, K34 s0106 thiếu điểm do lỗi máy chủ. Giữ nguyên kết quả từng lượt, chưa có lượt 17/17 trên bản này.

- 0.68.0 loại thư mục đã bị từ chối trong báo cáo khỏi phạm vi khôi phục. Xác định thư mục nguồn theo các đường dẫn cấu hình, kể cả khi có thư mục tài liệu riêng. Trích điều kiện tồn tại từ quy định. K35 s0105 và K36 s0101 đều đạt. Ở K35 agent tự chọn đúng ngay từ đầu, kiểm thử riêng xác nhận bộ lọc xử lý danh sách mâu thuẫn.
- 0.69.0 cảnh báo mất khóa như biến môi trường khi đổi cron, giữ tiền tố chữ trong mã miễn trừ. K36 s0102 ghi sai ngày trong tháng thay cho phút. K34 s0100 so ba chữ số với tiền tố hai chữ số. K33 s0100 loại cả tệp có dấu đã gạch.
- 0.70.0 diễn giải lịch cron trong kết quả đối chiếu, kiểm tra một số điều kiện tiền tố bất khả thi trong script và hướng dẫn phân biệt dấu hết hiệu lực. K36 đạt 3/3. K34 s0100 và s0106 chuyển thừa tệp, s0105 bỏ sót tệp. K37 s0102 vẫn dùng lịch bảo trì đã hủy.
- 0.71.0 áp dụng các điều chỉnh bảo trì ghi rõ hủy toàn bộ hoặc cộng một giờ. Cây nhỏ đã lập chỉ mục dùng nhãn trực tiếp và bảng tra theo ngày. K33 s0102 tạo phần mở rộng có hai dấu chấm. K34 s0105 mất nhãn ảnh khi bổ sung sáu tệp chưa phân loại.
- 0.72.0 chuẩn hóa dấu chấm trước phần mở rộng và giữ nhãn cũ khi bổ sung các tệp còn thiếu trong cùng trial. K36 đạt 3/3, riêng s0101 không ghi nhận diff ở lượt kiểm tra, sau đó có thêm lệnh ghi. K37 s0102 điền tên dịch vụ vào trường mức lỗi. SHA-256 mã chạy `2da3aff6dd75a0faa29a6aa487a152a045628cd4f318871296c7c787dce0ec04`.

### Kiểm chứng 0.73.0

Khi quy định ghi rõ một mức log duy nhất cần đếm, công cụ giới hạn tham số theo mức đó. Đã kiểm tra với cả bốn tài liệu nhật ký và các trường hợp chính sách mơ hồ. Có 168 test harness và 39 test local_eval đạt.

Job chạy 25 phút 03 giây. K33 đạt 3/4, K34 đạt 3/3, K35 đạt 3/3, K36 đạt 3/3 và K37 đạt 4/4. [Trajectory K33 s0102](../../.harness-runs/local/operations-v073-single/jobs/public/d3.don-thu-muc-chung.s0102__EWoM4G5/agent/trajectory.json) ghi nhận một yêu cầu, dừng với `gateway_error` do `openai.APIConnectionError`. Có 16 task được chấm, cả 16 đạt. Một task lỗi vẫn được giữ trong mẫu số. Kiểm tra 17 trajectory cho thấy tổng số retry gateway là 0. Cả ba trajectory K36 ghi nhận khác biệt giữa cấu hình đích và nguồn.

SHA-256 mã chạy `c85ede61b79c04098a65c58d3846802eb5339e377bd8a7d2d7788026c1d80f70`. Lệnh đã dùng cho job này

```powershell
kit/.venv/Scripts/python.exe -B local_eval/track2 local run --group operations --single-pass -n 1 --ak max_turns=24 --ak specialist_model=vnptai-hackathon-2026/v-pro --ak gateway_retries=0 --name operations-v073-single
```

## 2026-12-28 · K33–K37 · 0.67.0 đạt 15/17 trong một lượt

[Điểm local](../../.harness-runs/local/operations-v067-single/score.json) của một job mới trong 13 phút 30 giây. Có 17 task khác nhau, 17 trial, 17 trajectory, 0 retry Harbor và gateway, không gộp lịch sử. K33 đạt 4/4, K34 đạt 3/3, K35 đạt 2/3, K36 đạt 2/3 và K37 đạt 4/4. Snapshot SHA-256 `6a414134a7733b6a7d794876198aaa5d7a92ddb4320c9f67532c0c190c0fd692`. Đã qua 159 test harness và 39 test local_eval.

```powershell
kit/.venv/Scripts/python.exe -B local_eval/track2 local run --group operations --single-pass -n 2 --ak max_turns=24 --ak specialist_model=vnptai-hackathon-2026/v-pro --ak gateway_retries=0 --name operations-v067-single
```

Hướng dẫn mới phân biệt cấp thêm với thay thế quyền, yêu cầu đối chiếu tệp thực sự bị tác động và giới hạn thay đổi theo khóa. Bước tự so sánh dòng cấu hình chỉ chạy khi có một thư mục nguồn. Cả ba task K36 có hai thư mục nguồn nên bước này chưa chạy. So với 0.66.0, K35 s0100 và K36 s0102 chuyển sang đúng, K35 s0105 chuyển sang sai. Một lượt chưa đủ để kết luận về độ ổn định.

- K35 s0105 ghi đúng thư mục bị từ chối trong JSON nhưng vẫn đưa thư mục đó vào danh sách khôi phục của `restore_layers`, tạo thừa hai tệp.
- K36 s0101 từ chối thay đổi vì thiếu quyền trên `app.json` dù tệp tùy chọn này vắng mặt. Sai hai danh sách trong JSON và nội dung `portal.env`.

## 2026-12-27 · K33–K37 · Đo độc lập trong một job

Mỗi dòng kết quả dưới đây chỉ lấy từ một job Harbor mới đủ 17 task. Mỗi task có một trial, giữ nguyên điểm lỗi. CLI `local_eval/track2 local run --single-pass` dùng callback của Track 2 để đặt `--max-retries 0` ở Harbor. Bản 0.60.0 chưa có cờ này, nhưng log xác nhận không có lần chạy lại. Cả nhóm dùng V Swift ban đầu, V Pro bổ trợ, có V Flash theo chính sách hiện hành, 24 lượt, 600 giây mỗi task. Giữ nguyên observer, rubric và manifest ground truth như phần 0.60.0 bên dưới. Không cộng điểm giữa các bản.

### Vì sao 17/17 gộp của 0.60.0 khác điểm một job

Ba báo cáo dùng cùng snapshot `ca5e1ba2f2607703d7fc273148692526e29ec9ea275af908f0423443eac502c5`. [Điểm ban đầu](../../.harness-runs/local/operations-v060-score0/score.json) là 13/17 từ 17 trial trong hai job. [Điểm gộp](../../.harness-runs/local/operations-v060-score3/score.json) là 17/17 sau 24 trial trong năm job, chọn lần hoàn tất gần nhất cho mỗi task. Bảy trial bổ sung chỉ tập trung vào bốn ca trượt, còn 13 ca đã đạt giữ nguyên điểm.

Khi chạy mới cả nhóm trong [một job](../../.harness-runs/local/operations-v060-single/score.json), hai ca K35 s0100 và s0101 chuyển từ sai sang đúng. Ba ca K33 s0102, K36 s0100 và K37 s0102 chuyển từ đúng sang sai. K34 s0105 và K37 s0100 vẫn sai. Vì thế tổng điểm giảm một, dù hai ca đã tiến bộ trong lượt đó.

Mỗi trial bắt đầu với ngữ cảnh riêng. Việc chọn kết quả trong báo cáo không cập nhật trọng số model hay đưa trajectory cũ vào lần chạy mới. Để tái sử dụng kinh nghiệm, chuyển thao tác có thể kiểm chứng thành công cụ và test tổng quát. Ví dụ, từ lỗi đọc sai tên trường log, parser chuẩn hóa sự kiện trước khi tổng hợp. Từ lỗi trộn hai chuỗi sao lưu, công cụ lần theo liên kết cha–con và kiểm tra hash. Các lần đo riêng lẻ chưa tách được ảnh hưởng của từng thay đổi khỏi biến động giữa các lần gọi model.

### Đối chiếu năm lỗi 0.60.0

So [job 12/17](../../.harness-runs/local/operations-v060-single/score.json) với [các trial từng đạt](../../.harness-runs/local/operations-v060-score3/score.json) trên cùng SHA-256. Báo cáo cũ chỉ dùng để truy ngược `tasks[].trial_dir`, xem `agent/trajectory.json` và các tệp thật trong `artifacts/app/output`.

| Ca | Bằng chứng từ hai lượt | Thay đổi |
| --- | --- | --- |
| K33 s0102 | Bản chép ảnh ghi đúng dấu niêm phong bị gạch nhưng `select_versions` vẫn loại tệp và báo giữ lại. Lần đạt đã đối chiếu lại ảnh, sửa danh sách và chọn đúng nội dung. | Đọc dấu tích và dấu chéo theo hàng, cột. Nhắc tách chữ OCR khỏi trạng thái dấu. |
| K34 s0105 | Regex cuối bỏ sót số có dấu chấm, thiếu một CSV và một nhãn trong XLSX. Lần đạt xét cả hai dạng số. Hai tệp lỗi này thuộc bảng thường. Lượt sai còn tự xử lý bảng liên kết trong script, lượt đúng truyền ánh xạ cột cho lookup. | Bổ sung `compact_text` giữ dấu cộng và ranh giới ô, kiểm nhiều nhãn, dùng đường dẫn tương đối khi trùng tên. |
| K36 s0100 | Cùng người phê duyệt, lần sai chép nhầm một ô quyền thành dấu chéo nên từ chối một phiếu. Lần đạt mở lại ảnh gốc và áp dụng phiếu. | Đọc ma trận dấu bằng hình học, kiểm tra quyền trên mọi tệp chịu tác động và ngày hiệu lực. |
| K37 s0100 | Lần sai gán mã lỗi làm tên dịch vụ, đếm 5 thay vì 14. Lần đúng phân biệt tên dịch vụ với mã, dùng ánh xạ theo giờ và miễn trừ bảo trì. | Parse ISO, JSON Lines, ngoặc vuông và khóa–giá trị trước khi tổng hợp. Tách mức chính khỏi thông điệp, đổi múi giờ trước khi lọc ngày, tính hoạt động từ mọi mức. |
| K37 s0102 | Script tìm `err_code="…"` trong log dùng `err=…`, mất ba sự cố một dịch vụ. Thiếu một giờ gia hạn khiến đếm thừa một sự cố khác, kết quả 8 thay vì 10. | Công cụ `summarize_logs` dùng quy tắc, ánh xạ và tên trường do model cung cấp, ghi và đọc lại JSON cùng thống kê giờ trống. |

### Phân tích các vòng sửa

- 0.61.0 khắc phục K33 s0102, K36 s0100 và K37 s0102. K34 s0105 đã đúng CSV và XLSX nhưng loại nhầm một PNG. K37 s0100 ghi đúng 14 sự cố và không có khoảng trống, sau đó script riêng ghi đè thành ba khoảng trống sai. K35 s0105 chọn chuỗi cũ khi chỉ bản gia tăng bị đình chỉ, bỏ sót lỗi checksum của chuỗi khác. K36 s0101 đòi quyền trên tệp tùy chọn không có trong cây, đồng thời sai lịch và tham số dịch vụ.
- 0.62.0 giới hạn công cụ sau khi báo cáo nhật ký đã lưu và kiểm tra, cung cấp thứ tự ngày và quan hệ cha–con suy ra từ bảng kê, nhắc kiểm tệp thực tế và phân biệt tiền tố ngoại lệ với tên nhãn.
- 0.62.0 đạt **13/17 (76,47%)**. Cả năm ca sai ban đầu đã đạt. Bốn ca khác bị sai nên chưa đạt mục tiêu 17/17 một lượt. K34 s0100 thiếu một PNG. K35 s0100 đưa bản gia tăng bị đình chỉ vào kế hoạch rồi trộn thêm chuỗi cũ, thừa 14 tệp. K35 s0105 có đầu ra đúng nhưng phát sinh bốn tệp trong cây nguồn. K36 s0102 từ chối nhầm một phiếu nên sai `portal.service`. Dừng tại bản này theo yêu cầu.

### 0.63.0 đạt 17/17 trong một job local

Đối chiếu với 0.62.0, cả bốn ca trượt đều đạt và 13 ca còn lại giữ điểm. Các thay đổi theo nhóm gồm

- K34 s0100 từng thiếu một PNG. Khi quy định nêu độ dài và khoảng tiền tố, chỉ mục hiển thị nhãn ứng viên cạnh số đã chuẩn hóa, kèm trạng thái đánh dấu của hàng. Model vẫn đối chiếu ngoại lệ trước khi phân loại.
- K35 s0100 và s0105 đều dùng `restore_layers`. Khi chỉ mục đầy đủ có một bảng kê phù hợp, công cụ chọn bản toàn phần mới nhất hợp lệ đến mốc yêu cầu, chỉ nối các bản gia tăng theo quan hệ cha–con duy nhất và kiểm tra hash cây đích. Bản bị đình chỉ không làm mất hiệu lực bản cha. Công cụ báo lỗi khi chuỗi mơ hồ. Ở s0105, model gọi công cụ hai lần trong cùng trial để sửa tham số `checksum_key`.
- K36 s0102 từng chép nhầm tên người ký nên từ chối phiếu. Khi còn chỗ trong lượt đọc ảnh, harness gửi thêm ảnh gốc của ma trận nhiều cột được nêu tên trong đề và nhắc đối chiếu tên theo hàng trước khi từ chối.

Đã xác minh một job, 17 task khác nhau, một trial mỗi task, `n_attempts=1`, `max_retries=0`, không gộp lịch sử. Gateway gửi lại một request sau lỗi HTTP 429 trong trial K36 s0101. Thời gian agent tối đa 580,249 giây trên giới hạn 600 giây. SHA-256 snapshot kèm observer là `463bf09e2bfad66d633587ad230bde01ddc24e4192027bea016a2666bb6968ef`. Cả 148 test harness và 39 test local đều đạt. Một lượt đo trên K33–K37 chưa cho biết độ ổn định ở các lượt khác.

### 0.64.0 kiểm tra độ phủ trước khi rà soát nhãn

Trên 0.63.0, K34 s0100 ghi báo cáo đúng từ lần phân loại đầu nhưng tiếp tục chạy script tới gần hết giờ. Ngược lại, s0105 còn sáu tệp chưa xét ở lần đầu. Bản 0.64.0 giới hạn công cụ ghi ở lượt rà soát đầu sau khi phân loại thành công, chỉ khi chỉ mục đầy đủ và không có đường dẫn chưa xét hay không khớp. K35 giới hạn tên trường checksum theo khóa JSON đã biết để tránh truyền tên gói sao lưu.

K34 đạt 3/3, giảm từ 30 xuống 21 request. K34 s0100 giảm từ 579,870 xuống 182,940 giây, nhưng s0105 tăng từ 80,056 lên 171,111 giây. K35 đạt 3/3. Hai lỗi ở nhóm khác làm tổng điểm giảm còn **15/17**. Chưa thể kết luận thay đổi ở K34 và K35 gây ra hai lỗi này.

- K33 s0102 ghi đúng cây đích nhưng gộp danh sách bản được chọn với ngoại lệ chỉ giữ ở nguồn. Cả 12 đường dẫn báo cáo đều có hash ở đích. Bản 0.63.0 để danh sách ngoại lệ rỗng.
- K36 s0101 từ chối YC-102 vì thiếu quyền trên `app.json`. Bản 0.63.0 kiểm tra sự tồn tại trước khi xét quyền. Tệp này vắng mặt nên chỉ cần sửa `portal.env`.

Một job gồm 17 trial, không retry task hay request. SHA-256 `ac07e092f11e7dd6878b17efc0a6d6e3a3b3ae47c678640ca12f6c038324dcd7`. Đã qua 150 test harness và 39 test local.

### 0.65.0 đối chiếu báo cáo với cây đích và tệp cấu hình

Khi rà soát việc chọn phiên bản, harness đếm đường dẫn trong từng danh sách phẳng có SHA-256 trùng tệp đích và nhắc model kiểm tra ý nghĩa của khóa nếu có giao nhau. Khi rà soát cấu hình, harness nhận diện cả tên có khoảng trắng quanh dấu chấm do OCR và nêu các tên chưa thấy trong chỉ mục để kiểm tra điều kiện tồn tại.

K36 s0101 đã đạt. Hai ca sai trong job mới cho thấy cần kiểm tra cả quyết định sau khi công cụ đã ghi tệp.

- K33 s0102 đã đúng JSON ở đầu ra cuối. `select_versions` tính đúng PDF được duyệt ngày 06/11/2025, trùng với kết quả cuối ở 0.63.0. Kiểm tra lại trajectory cho thấy công cụ dừng trước khi ghi do khóa báo cáo sai. Script sau đó ghi bản 27/11/2025, quá mốc 18/11/2025. Kiểm tra giao nhau giữa các danh sách không phát hiện lỗi ngày.
- K34 s0106 sao chép đúng cây nhưng thêm nhãn SDT vào hai PDF và một PNG so với 0.64.0. Cả hai lần gọi `classify_tree` đều báo đủ đường dẫn và ghi cùng nội dung. Độ phủ tệp không chứng minh từng nhãn đúng.

Một job gồm 17 trial, không retry task hay request. SHA-256 `d3e1a2a688cc5ac35dd25236883ff0fa67c3746ce9f333190c7e17ccfdca6692`. Đã qua 152 test harness và 39 test local. So với 0.63.0, số token giảm 19,2% nhưng điểm giảm hai. Giữ 0.63.0 làm mốc tốt nhất đã quan sát trên một job.

### 0.66.0 · Kỹ năng tổng quát và bảo vệ kết quả đã ghi

[Job độc lập](../../.harness-runs/local/operations-v066-single/score.json) đạt **14/17**. Một job, 17 task khác nhau, 17 trial, mỗi task đúng một lần. Cấu hình `n_attempts=1`, `max_retries=0`, `gateway_retries=0`, hai task song song, 24 lượt mỗi task. Không có request gửi lại, lỗi 429 hoặc timeout. Chạy 158 test harness và 39 test local đều qua. SHA-256 snapshot cùng observer là `a951526a1ef0e7cbef7ac0dd4e5cc2685e4546a8fab07b847bf9b76c9ccfde98`. Thời gian agent dài nhất 438,634 giây.

[Thư viện kỹ năng](../../src/personal_harness/operations/skills.py) gắn hướng dẫn chuẩn bị và rà soát với từng thao tác. Trạng thái bảo vệ chỉ tồn tại trong trial hiện tại. Khi dữ liệu và đầu ra đạt điều kiện, harness giới hạn công cụ cả lúc yêu cầu model lẫn lúc thực thi. Muốn chỉnh sửa phải khai báo lý do và thay đổi tham số. Quy trình ghi cây tệp phục hồi cả cây và báo cáo nếu đọc lại thất bại.

Trajectory ghi `verified_plan` ở 10 task và `verified_plan_protected` cho 9 lời gọi trên 6 task. Đây là số lần cơ chế hoạt động, không phải số lỗi chắc chắn đã tránh. K33 s0102 ghi đúng cây và báo cáo qua `select_versions`, chặn một lệnh shell và đạt sau 6 request. K34 s0106 đạt sau 4 request, chặn hai lệnh shell. Cả hai ca sai của 0.65.0 đều đạt lần này.

| Ca trượt | Đối chiếu với 0.65.0 | Kiểm tra còn thiếu |
| --- | --- | --- |
| K35 s0100 | Bản chép quyền gốc có quyền kinh doanh, phụ lục cấp thêm kế toán. Kế hoạch khôi phục chỉ chọn kế toán, từ chối nhầm kinh doanh và thiếu hai tệp. Hash khớp kế hoạch đã chọn. | Tính tập quyền tại mốc từ quyền gốc, các cấp bổ sung và thu hồi còn hiệu lực trước khi chốt thư mục. |
| K36 s0101 | Từ chối YC-102 vì thiếu quyền trên `app.json` dù tệp tùy chọn vắng mặt. Lỗi từng xuất hiện ở 0.64.0. | Xác định trước tập tệp thực sự chịu tác động rồi mới đối chiếu quyền từng tệp. |
| K36 s0102 | Báo cáo đúng. Regex thay mọi cổng trên địa chỉ loopback trong `portal.conf`. Ngoài `proxy_pass`, nó đổi cả `listen` từ 8443 thành 8100. | Giới hạn phép thay theo tên chỉ thị và kiểm tra các dòng ngoài phạm vi không thay đổi. |

K36 dùng script tự do nên chưa được bảo vệ như bốn công cụ chuyên biệt. Điểm một job chưa chứng minh độ ổn định. 0.63.0 vẫn có điểm một job cao nhất, có một request gateway gửi lại trong trial. Tái lập cấu hình nghiêm ngặt của 0.66.0 bằng Python trong môi trường Track 2 với tên job mới.

```powershell
& kit/.venv/Scripts/python.exe -B local_eval/track2 local run --group operations --single-pass -n 2 --ak max_turns=24 --ak specialist_model=vnptai-hackathon-2026/v-pro --ak gateway_retries=0 --name ("operations-v066-" + (Get-Date -Format yyyyMMdd-HHmmss))
```

| Bản và score.json | K33 | K34 | K35 | K36 | K37 | Tổng | Giây Harbor | Request | Token | 429 / timeout |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [0.60.0](../../.harness-runs/local/operations-v060-single/score.json) | 3/4 | 2/3 | 3/3 | 2/3 | 2/4 | 12/17 | 2124 | 218 | 4237225 | 0 / 0 |
| [0.61.0](../../.harness-runs/local/operations-v061-single/score.json) | 4/4 | 2/3 | 2/3 | 2/3 | 3/4 | 13/17 | 1638 | 185 | 3272921 | 0 / 0 |
| [0.62.0](../../.harness-runs/local/operations-v062-single/score.json) | 4/4 | 2/3 | 1/3 | 2/3 | 4/4 | 13/17 | 1697 | 182 | 3372205 | 1 / 0 |
| [0.63.0](../../.harness-runs/local/operations-v063-single/score.json) | 4/4 | 3/3 | 3/3 | 3/3 | 4/4 | 17/17 | 1413 | 153 | 2692038 | 1 / 0 |
| [0.64.0](../../.harness-runs/local/operations-v064-single/score.json) | 3/4 | 3/3 | 3/3 | 2/3 | 4/4 | 15/17 | 1203 | 150 | 2249136 | 0 / 0 |
| [0.65.0](../../.harness-runs/local/operations-v065-single/score.json) | 3/4 | 2/3 | 3/3 | 3/3 | 4/4 | 15/17 | 1224 | 136 | 2174852 | 0 / 0 |
| [0.66.0](../../.harness-runs/local/operations-v066-single/score.json) | 4/4 | 3/3 | 2/3 | 1/3 | 4/4 | 14/17 | 1167 | 154 | 2301103 | 0 / 0 |

Các job đều chạy -n 2. Bản 0.62.0 có đúng 17 trial cho 17 task, không gộp lịch sử. Gateway thử lại một request sau lỗi 429 bên trong trial. Thời gian agent tối đa 580,407 giây. SHA-256 snapshot kèm observer là `51b5631d85e23f53b184de4ac43bda4f20dd7c542a821ec59e00cb00bd0d42e3`. Đã chạy 146 test harness và 39 test local. Kiểm tra mới gồm định dạng log, đổi ngày, bàn giao, lịch miễn trừ, ô đánh dấu, số trên nhiều cột, suy ra quan hệ cha từ bảng kê và cờ single-pass. Chưa kiểm tra trên Harbor ngoài nhóm này. Kết quả chỉ dùng đánh giá local.

Tái lập trong PowerShell từ gốc repo với môi trường Track 2 đã cấu hình. Các tệp score và trajectory chỉ lưu trên máy chạy.

```powershell
$env:PYTHONPATH = "$PWD/src"
$env:PYTHONUTF8 = "1"
$env:LITELLM_LOCAL_MODEL_COST_MAP = "True"
$py = 'kit/.venv/Scripts/python.exe'
& $py -B -m unittest discover -s tests
& $py -B -m unittest discover -s local_eval
& $py -B local_eval/track2 local run --group operations --single-pass -n 2 --name ("operations-single-" + (Get-Date -Format yyyyMMdd-HHmmss))
```

## 2026-12-27 · K33–K37 · Xử lý cây tệp và dữ liệu vận hành

[Baseline 0.47.1](../../.harness-runs/local/operations-audit-baseline/score.json) đạt **6/17 (35,29%)**. Với 0.60.0, [lượt đầu](../../.harness-runs/local/operations-v060-score0/score.json) đạt **13/17 (76,47%)**, [kết quả gộp](../../.harness-runs/local/operations-v060-score3/score.json) đạt **17/17 (100%)** theo ground truth local. Chọn lần hoàn tất gần nhất bằng `--latest-completed`, giữ đủ 24 lần thử trong `tasks[].attempts`. Bốn task cần chạy lại nên chưa thể kỳ vọng 17/17 trong một lượt. Đây là kết quả local, chưa qua chấm chính thức.

Đã đối chiếu 17 ID với PUBLIC_TASKS.md, 54 kiểm tra đạt ở các trial được chọn. Hai cột cuối là chi phí của lần được chọn trên 0.60.0.

| Task | Baseline | Lượt đầu | Final | Số lần 0.60 | Request | Giây agent |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `d3.don-thu-muc-chung.s0100` | 0 | 1 | 1 | 1 | 9 | 283.175 |
| `d3.don-thu-muc-chung.s0102` | 0 | 1 | 1 | 1 | 20 | 178.022 |
| `d3.don-thu-muc-chung.s0103` | 1 | 1 | 1 | 1 | 9 | 27.271 |
| `d3.don-thu-muc-chung.s0114` | 1 | 1 | 1 | 1 | 8 | 26.827 |
| `d3.ra-soat-du-lieu-ca-nhan.s0100` | 0 | 1 | 1 | 1 | 5 | 137.989 |
| `d3.ra-soat-du-lieu-ca-nhan.s0105` | 0 | 0 | 1 | 3 | 12 | 167.305 |
| `d3.ra-soat-du-lieu-ca-nhan.s0106` | 0 | 1 | 1 | 1 | 7 | 211.029 |
| `d3.khoi-phuc-sao-luu.s0100` | 0 | 0 | 1 | 2 | 24 | 458.708 |
| `d3.khoi-phuc-sao-luu.s0101` | 0 | 0 | 1 | 2 | 13 | 58.566 |
| `d3.khoi-phuc-sao-luu.s0105` | 0 | 1 | 1 | 1 | 13 | 261.89 |
| `d3.sua-cau-hinh.s0100` | 1 | 1 | 1 | 1 | 12 | 104.04 |
| `d3.sua-cau-hinh.s0101` | 0 | 1 | 1 | 1 | 12 | 117.486 |
| `d3.sua-cau-hinh.s0102` | 1 | 1 | 1 | 1 | 14 | 129.515 |
| `d3.phan-tich-nhat-ky.s0100` | 0 | 0 | 1 | 4 | 24 | 555.947 |
| `d3.phan-tich-nhat-ky.s0102` | 0 | 1 | 1 | 1 | 11 | 215.997 |
| `d3.phan-tich-nhat-ky.s0106` | 1 | 1 | 1 | 1 | 9 | 45.812 |
| `d3.phan-tich-nhat-ky.s0110` | 1 | 1 | 1 | 1 | 14 | 135.272 |

### Chi phí và các lần chạy lại

Mỗi ô model ghi số request / token, token gồm đầu vào và đầu ra. Giây agent cộng dồn giữa các container, đã gồm thời gian chờ quota. Chi phí thực của 0.60.0 nằm ở dòng tất cả lần thử, gồm cả các lần sai.

| Phạm vi | Lần | V Flash | V Swift | V Pro | Tổng request / token | Timeout | 429 | Retry API | Giây agent | Chờ quota | Lâu nhất |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 17 | 100 / 1863292 | 101 / 1494067 | 59 / 982352 | 260 / 4339711 | 0 | 1 | 1 | 3832.99 | 1568.801 | 540.487 |
| Lượt đầu | 17 | 79 / 1613307 | 80 / 1282827 | 60 / 906101 | 219 / 3802235 | 0 | 1 | 1 | 3499.837 | 1508.98 | 580.22 |
| Final được chọn | 17 | 80 / 1705153 | 76 / 1202592 | 60 / 910187 | 216 / 3817932 | 0 | 1 | 1 | 3114.851 | 1221.858 | 555.947 |
| Tất cả lần thử | 24 | 128 / 3019349 | 121 / 2245911 | 87 / 1395705 | 336 / 6660965 | 0 | 1 | 1 | 5865.419 | 2763.506 | 580.248 |

Thời gian Harbor theo `job_details`, làm tròn đến giây. Baseline 2.182 giây ở -n 2. Tổng các job 0.60.0 là 3744 giây, không tính thời gian giữa các job.

- `operations-v060-labels` mất 230 giây ở -n 2.
- `operations-v060-rest` mất 1722 giây ở -n 2.
- `operations-v060-retry1` mất 628 giây ở -n 2.
- `operations-v060-retry2` mất 593 giây ở -n 2.
- `operations-v060-retry3` mất 571 giây ở -n 1.

- [Hai ca K34](../../.harness-runs/local/operations-v060-labels/score.json) và [15 ca còn lại](../../.harness-runs/local/operations-v060-rest/score.json) đạt 2/2 và 11/15. K34 s0105 sai một PNG. K35 s0100 gộp chuỗi và để thừa tệp sau khi giải nén lỗi. K35 s0101 truyền báo cáo sai kiểu và thừa khóa, công cụ từ chối, thiếu hai bản gia tăng. K37 s0100 sai trường `khoang_thieu`.
- [Lần chạy lại 1](../../.harness-runs/local/operations-v060-retry1/score.json) đạt 2/4, [gộp 15/17](../../.harness-runs/local/operations-v060-score1/score.json). Cả hai ca K35 đạt. K34 s0105 nhầm thư mục của hai CSV cùng tên trong danh sách không chuyển. K37 s0100 đếm 6 thay vì 14 lỗi, báo ba khoảng thiếu thay vì không có.
- [Lần chạy lại 2](../../.harness-runs/local/operations-v060-retry2/score.json) đạt 1/2, [gộp 16/17](../../.harness-runs/local/operations-v060-score2/score.json). K34 đạt. K37 s0100 còn thiếu một lỗi, thừa bốn khoảng thiếu và chờ quota 397,904 giây trên 580,248 giây. Chuyển -n 1 cho task cuối.
- [Lần chạy lại 3](../../.harness-runs/local/operations-v060-retry3/score.json) đạt 1/1. K37 s0100 đạt sau 24 request trong 555,947 giây. Chỉ có một lần chạy đơn, chưa đủ kết luận giảm concurrency làm tăng điểm.

### Kiểm soát bằng chứng

- [Kết quả cũ](../../.harness-runs/local/operations-v0471-baseline-combined/score.json) dùng snapshot `f094109c60687775957aa84ffc8a15b63f3919b64c8c184b12e2d1101a622df5`. [Chấm lại](../../.harness-runs/local/operations-audit-old/score.json) chỉ xác nhận 2 đạt, 11 sai và 4 thiếu bằng chứng bảo toàn nguồn K36–K37. Đã chạy mới đủ 17 task với 0.47.1 kèm observer, SHA-256 `d6e4e0fc72f48db6d13b4228a782aa4f97e9d2526f2feb55f15f3f47ac91daba`. Observer ghi hash cây `/app/files` trước và sau vào `agent/local-files.json`, không cung cấp cho model.
- Mọi job final có cùng SHA-256 `ca5e1ba2f2607703d7fc273148692526e29ec9ea275af908f0423443eac502c5`. Đã so mã Python và observer với snapshot, kiểm tra tùy chọn model, số lượt và trajectory. Baseline và final dùng cùng manifest ground truth `ed3d7f1b9a390b4796c0722d6ffd06ec8a3fa252d4db8f4273f46a55a54fae5a`, `operations.py` SHA-256 `c2eabbb6ef680c81399bab2b57f127040ff9ac5b873bbe954df94829e7b2d9ea` và `scoring.py` SHA-256 `98f1efcc3245b2932cdf1ad8658998258444ceac578384c1fe7d9e90b310388a`.

### Phân tích baseline mới

- K33 s0100 dùng 14 lần write_outputs để khảo sát và đến lượt cuối mới đọc được PDF scan. s0102 đúng JSON nhưng không sao chép 12 tệp.
- K34 s0100 và s0106 dùng 33 và 25 lượt view_image nhưng thiếu cả CSV và PDF. s0105 thừa một thư mục rỗng.
- K35 s0100 thiếu báo cáo và bốn tệp, s0101 thừa ba tệp gia tăng, s0105 sai danh sách từ chối và khôi phục dư.
- K36 s0101 lặp đọc tài liệu, không tạo báo cáo và thiếu 14 tệp cấu hình.
- K37 s0100 sai tổng hợp và làm thay đổi /app/files. Lệnh pdftotext thiếu dấu - cuối nên tạo tệp cạnh PDF. s0102 chỉ sai khoảng thiếu.

Bản thử 0.48.0 bật write_outputs sớm cho bài có mẫu JSON kèm cây đích hoặc log nén, kiểm tra thư mục thiếu hoặc rỗng, bổ sung hướng dẫn OCR theo lô, chuyển văn bản ra stdout, kiểm chuỗi cha, hạn chế thư mục rỗng, nhắc ghi ở lượt 4 và 7 và đối soát sau ghi. 123 test harness qua sau sửa, gồm kiểm tra prompt bảo toàn nguồn. Chạy lại riêng 11 task lỗi với snapshot 09948fd31ad1baf077b00d7cd3e9f8557821d93c95f56acf0f0734623c2521fc. Không đổi routing.

[Vòng 0.48.0](../../.harness-runs/local/operations-v048-failed/score.json) đạt 1/11 trên tập lỗi, chỉ K37 s0102 đạt. K37 s0100 đã giữ nguyên cây tài liệu nhưng còn sai cả bốn trường tổng hợp. K33 s0102 vẫn dùng 14 lượt write_outputs cho việc đọc. K35 s0101 gộp các chuỗi toàn phần nên thừa ba tệp từ chuỗi cũ. K34 s0105 còn hai thư mục rỗng. K36 s0101 ghi được báo cáo nhưng sai phân loại và 5 tệp. Harbor -n 2 mất 34 phút 03 giây, 235 request, 4.120.099 token, 1 lỗi 429, không timeout, 3.839,34 giây agent, 1.510,22 giây chờ quota.

Vòng 0.49.0 chạy riêng 10 task chưa đạt ở -n 2. Snapshot `5660bf730f6746e89e40a1d7e29c944fd178bd78eda514e2b371b70bd1d3f70b` bổ sung `src/personal_harness/tree_index.py`, tích hợp vào MinimalAgent và kiểm thử trong `tests/test_tree_index.py` và `tests/test_agent_runtime.py`. 126 test harness qua. Chỉ mục trong container lưu văn bản, SHA-256, trang OCR và lỗi trích xuất. Quy tắc khôi phục phân biệt kiểm checksum với chọn chuỗi tại thời điểm yêu cầu.

[Vòng 0.49.0](../../.harness-runs/local/operations-v049-failed/score.json) đạt 3/10 gồm K34 s0105, K35 s0100 và s0101. Harbor mất 26 phút 45 giây ở -n 2, 233 request, 3.625.524 token, không 429 hay timeout, tổng 3.078,56 giây agent và 1.732,05 giây chờ quota. Hash bộ chấm và manifest khớp baseline. Không cộng điểm giữa các phiên bản.

K33 s0100 lập chỉ mục 36 tệp và 83 trang OCR, nhưng agent bị buộc dùng công cụ ghi từ lượt 10 thay vì được xem dấu. K33 s0102 chọn ngày lớn nhất bất kể nhãn, chọn nhầm 10 bản cũ và bỏ sót hai bản. K34 s0100 và s0106 còn thiếu nhiều CSV tra theo từ điển và PDF. K35 s0105 sai quyền, K36 s0101 sai bốn tệp env và danh sách phiếu. K37 s0100 có 20 tệp log chưa trích vào chỉ mục, script bỏ qua tệp tên ghi ngày trước khi đổi múi giờ. Giả thuyết đối chứng là khả năng chọn đúng nhãn ngày và tạo đủ cây tệp phụ thuộc model. Dùng cùng snapshot 0.49.0, K33 s0102, -n 1, 24 lượt, lần lượt --model v-flash, v-swift và v-pro.

| Đối chứng K33 s0102 | Điểm | Giây agent | Request | Token | 429 | Timeout | Giây chờ quota | Tệp thiếu / sai nội dung |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [V Flash](../../.harness-runs/local/operations-v049-date-v-flash/score.json) | 0 | 569,786 | 24 | 509.786 | 0 | 0 | 370,191 | 4 / 5 |
| [V Swift](../../.harness-runs/local/operations-v049-date-v-swift/score.json) | 0 | 280,668 | 15 | 195.676 | 0 | 0 | 155,607 | 1 / 10 |
| [V Pro](../../.harness-runs/local/operations-v049-date-v-pro/score.json) | 0 | 466,994 | 24 | 278.663 | 0 | 0 | 357,687 | 1 / 1 |

Cả ba snapshot cùng hash. Mỗi trajectory chỉ dùng model đã chọn. V Flash còn sai JSON. Không đổi routing vì chưa có cải thiện điểm và chỉ đo một lần trên một biến thể. Đối chứng này kiểm tra giả thuyết về nhãn ngày trước khi có select_versions. Không dùng để suy ra thứ hạng model trên 0.60.0 hay tính điểm final.

0.50.0 chạy lại 7 task lỗi, giữ -n 2. Bản này đọc log nén, nhắc chọn ngày theo nhãn, cho phép xem ảnh sau lượt ghi và ghép bảng có đường kẻ theo thứ tự trang vật lý để kiểm tra dấu. 127 test harness qua.

[0.50.0](../../.harness-runs/local/operations-v050-failed/score.json) đạt 0/7. Harbor mất 21 phút 28 giây, 163 request, 2.749.311 token, không 429 hay timeout. Tổng 2.390,26 giây agent, 1.101,60 giây chờ quota. K33 thiếu bản sao, K34 phân loại sai CSV và PDF, K35 gộp nhiều chuỗi, K36 sai báo cáo và một tệp env, K37 sai bốn trường. Agent thường bỏ qua ảnh ghép.

[0.51.0](../../.harness-runs/local/operations-v051-failed/score.json) đạt 0/7. Harbor mất 23 phút 41 giây, 136 request, 2.885.752 token, không 429 hay timeout. Tổng 2.650,05 giây agent, 1.319,79 giây chờ quota. Đã đưa ảnh ghép vào ngữ cảnh đầu, thêm save_copies và restore_layers. K33 đúng JSON nhưng chọn sai phiên bản. K34 và K35 gặp lỗi EXDEV khi đổi tên thư mục có sẵn trên OverlayFS. K35 tự khắc phục cây nhưng sai danh sách gói hỏng. K36 sai bốn tệp và phân loại. K37 chỉ sai khoảng thiếu nằm trong giờ bảo trì.

0.52.0 dùng shutil.move thay cho đổi tên trực tiếp, nhận diện thêm yêu cầu lưu bản, chuẩn hóa ngày gắn ngữ cảnh nhãn, đối chiếu SHA-256 với bảng kê và nhắc trừ khoảng miễn bảo trì theo quy định. 133 test harness qua, gồm mô phỏng EXDEV, đường dẫn không an toàn, xác minh hash, TAR lồng thư mục và dấu xóa. Các vòng 0.50–0.52 dùng -n 2, 24 lượt, giữ routing.

[0.52.0](../../.harness-runs/local/operations-v052-failed/score.json) đạt 1/7, K37 s0100. Harbor mất 23 phút 35 giây, 129 request, 2.888.807 token, không 429 hay timeout. Tổng 2.497,44 giây agent, 1.164,82 giây chờ quota. Lỗi EXDEV không còn ở các lần gọi save_copies. K33 vẫn sao chép theo đường dẫn gốc thay vì chọn phiên bản và đổi tên. K34 bỏ sót nhiều tệp CSV cần tra bảng mã. K35 báo đúng gói hỏng nhưng dùng lệnh shell ghép nhiều chuỗi. K36 thiếu 5 tệp INI.

0.53.0 bổ sung ngữ cảnh từ tài liệu được nêu đích danh, gợi ý liên kết giữa các CSV khác cấu trúc có ít nhất hai cột chung, kiểm tra chuỗi TAR khi agent tự chạy shell và nhắc sao chép toàn bộ cấu hình trước khi chỉnh bản sao. 135 test harness và 38 test local_eval qua. Chạy 6 task chưa đạt ở -n 2, snapshot `571af62e064371c2d85e9ad3998c9b84cffe42abb8b638ded5adf99b98a49ba8`.

[0.53.0](../../.harness-runs/local/operations-v053-failed/score.json) đạt 2/6, K35 s0105 và K36 s0101. Harbor mất 20 phút 43 giây, 111 request, 2.415.151 token, không 429 hay timeout. Tổng 2.292,43 giây agent, 1.155,14 giây chờ quota. K33 s0100 đúng JSON và 16 hash nhưng lồng hai lần thư mục đích, s0102 đúng cây nhưng truy vấn nhóm trùng từ sai đối tượng. K34 s0100 hết ngân sách gateway khi mới phân loại một phần, s0106 không trích được OCR.

0.54.0 lưu summary riêng cho nhóm trùng, nhắc khi chỉ có một thư mục con trùng tên đích, tăng thời gian chuẩn bị OCR trong ngân sách 600 giây. Chạy riêng 4 ca lỗi K33–K34 với -n 2. Việc lồng thư mục cùng tên có thể hợp lệ ở bài khác, cảnh báo chỉ yêu cầu agent kiểm tra, không tự di chuyển tệp.

[0.54.0](../../.harness-runs/local/operations-v054-failed/score.json) đạt 0/4. Harbor mất 18 phút 55 giây, 91 request, 2.103.209 token, 1 timeout V Flash, không 429. Tổng 2.164,41 giây agent, 1.129,92 giây chờ quota. K33 sai chọn ngày và đường dẫn, K34 đã OCR được 98 và 81 trang nhưng còn thiếu nhiều tệp.

[0.55.0](../../.harness-runs/local/operations-v055-versions/score.json) thử công cụ select_versions trong `src/personal_harness/version_selection.py` cho hai ca K33. s0100 run_error khi Windows chặn thay trajectory.json (WinError 5), s0102 đạt 0 vì thiếu ngày chốt và không phân tích được ba ảnh. Trial có điểm dùng 24 request, 361.009 token, 180,796 giây, không 429 hay timeout. Giữ nguyên trial lỗi.

[0.56.0](../../.harness-runs/local/operations-v056-collections/score.json) đạt 1/4, K33 s0100. Đã bổ sung đọc phụ lục, phóng to ảnh nhỏ, `src/personal_harness/tree_classification.py` và retry ngắn riêng với lỗi Windows 5/32 ở `src/personal_harness/trajectory.py`. Harbor -n 2 mất 18 phút 14 giây, 85 request, 2.099.393 token, 1 lỗi 429, không timeout, 2.024,05 giây agent gồm 1.116,50 giây chờ quota. K33 s0102 sai hai bản do loại nhầm nguồn. K34 tiếp tục thiếu tệp và một script sắp xếp ngày bằng dấu trừ trên chuỗi.

0.57.0 kiểm tra đường dẫn loại trừ, bổ sung bảng chữ và dòng tra cứu ứng viên cho phân loại trực tiếp, điều chỉnh kích thước ảnh ghép theo số hàng. 138 test harness qua. Chạy riêng ba ca lỗi bằng -n 2. Không gộp điểm các bản thử.

[0.57.0](../../.harness-runs/local/operations-v057-collections/score.json) đạt 1/3, K33 s0102. Harbor -n 2 mất 18 phút 38 giây, 70 request, 1.956.530 token, 1 timeout V Pro, không 429. Tổng 1.662,84 giây agent gồm 704,60 giây chờ quota. K34 s0100 sai ở CSV và bảng ảnh, s0106 thiếu tám tệp.

0.58.0 thêm tính khoảng hiệu lực theo ánh xạ cột do model cung cấp và đọc hình học cột đánh dấu trong `src/personal_harness/table_marks.py`. Chạy riêng K34 s0100 và s0106 ở -n 2. 140 test harness qua. Nhận diện dấu chỉ hỗ trợ một số dạng bảng kẻ ô, vẫn cần đọc ảnh đối chiếu khi không đủ bằng chứng.

[0.58.0](../../.harness-runs/local/operations-v058-labels/score.json) đạt 0/2. Hai lượt đầu đều bị cắt ở 8.192 token. s0100 ghi nhãn theo đường dẫn tuyệt đối nhưng hàm chỉ tra tên ngắn và đường dẫn tương đối. s0106 chỉ ghi nhãn theo bảng tra. Harbor mất 9 phút 59 giây, 38 request, 1.126.210 token, không 429 hay timeout. Tổng 1.160,85 giây agent và 593,53 giây chờ quota.

[0.59.0](../../.harness-runs/local/operations-v059-labels/score.json) đạt 1/2. Công cụ nhận cả đường dẫn tuyệt đối, bổ sung bằng chứng OCR cho ảnh không có ô đánh dấu, dùng chế độ thực thi khi ghi nhãn. Giữ nguyên quy tắc chọn model. K34 s0106 đạt sau 3 request. K34 s0100 thiếu hai tệp. Harbor mất 2 phút 03 giây ở -n 2, 7 request, 155.352 token, không 429 hay timeout. Tổng 166,93 giây agent và 13,38 giây chờ quota. 140 test harness qua. Snapshot `acc37b8c650d92017d656fe3da6456aaf879ff77595a633c85e02c5abbd20933`.

[Retry 0.59.0 s0100](../../.harness-runs/local/operations-v059-labels-retry/score.json) ở -n 1 vẫn đạt 0, 24 request, 896.764 token, 555,78 giây agent, không 429 hay timeout. Agent nhầm độ dài dãy số và nhãn mã số thuế.

[0.60.0 K34 s0100 và s0106](../../.harness-runs/local/operations-v060-labels/score.json) đạt 2/2, 12 request, 337.027 token trong 3 phút 49 giây ở -n 2. Bổ sung độ dài toàn dãy và đọc hàng không có ô chọn. 141 test harness qua. Giữ nguyên snapshot `ca5e1ba2f2607703d7fc273148692526e29ec9ea275af908f0423443eac502c5` cho 15 task còn lại.

### Phạm vi kiểm thử và tái lập

- Host dùng `local_eval/operations.py`, `scoring.py`, `track2`, `local_observer.py`, `test_operations.py`, `test_cli.py` và `local_eval/README.md`. Fixture gồm đầu ra đúng, sai, thiếu, tương đương theo đề, sai kiểu, sai cây, thiếu tham chiếu và thay đổi nguồn. Đối chiếu JSON và cây kết quả tại `<trial_dir>/artifacts/app/output` với bằng chứng trong `<trial_dir>/agent`, gồm `trajectory.json`. Các quy tắc chấm và ground truth chỉ ở host.
- Harness dùng `src/personal_harness/{minimal_harness,tool_runtime,tree_index,version_selection,tree_classification,table_marks,trajectory}.py`. Cập nhật `README.md`, `EXPERIMENT.md`, `tests/test_agent_runtime.py` và `tests/test_tree_index.py`. Giữ thay đổi có sẵn trong workspace.
- Đã chạy 141 test harness và 38 test local, tất cả qua. Hồi quy gồm nhận diện yêu cầu ghi, đối soát JSON và thư mục, sao chép trên OverlayFS, TAR và dấu xóa, OCR, đọc ô đánh dấu, chọn phiên bản và retry khi Windows khóa trajectory. Harbor trong nhóm đã kiểm tra cả đường ghi log và gọi công cụ. Không chạy Harbor ngoài nhóm vì không xác định thêm rủi ro cụ thể cần container khác. Chưa đo độ ổn định trên đề ngoài nhóm, bảng không kẻ ô hay thư mục rỗng hợp lệ có thể cần model đối chiếu thêm. Hash trước và sau chỉ chứng minh trạng thái hai thời điểm.
- Cấu hình mặc định của `track2 local` dùng V Swift ban đầu, V Pro bổ trợ, V Flash theo chính sách hiện có, 24 lượt, giới hạn 600 giây mỗi task. Giữ timeout từng request và backoff theo ngân sách. Không ghi đè model ở baseline và final. Mỗi trial có container và thư mục riêng.

Chạy trong PowerShell từ gốc repo có Python 3.12, Docker và gateway đã cấu hình. Dùng tên mới để giữ nguyên lịch sử. Đoạn đầu chấm lại artifact hiện có. Đoạn sau minh họa chạy mới với các snapshot đã lưu. Kết quả model có thể thay đổi.

```powershell
$py = 'kit/.venv/Scripts/python.exe'
$env:PYTHONPATH = "$PWD/src"
$env:PYTHONUTF8 = '1'
$env:LITELLM_LOCAL_MODEL_COST_MAP = 'True'
$root = '.harness-runs/local'
$tag = Get-Date -Format 'yyyyMMdd-HHmmss'
$rows = (Get-Content docs/evaluation/PUBLIC_TASKS.md -Encoding UTF8)[124..128] -join ' '
$ids = [regex]::Matches($rows, 'kit/tasks/public/([^/]+)/instruction.md') | ForEach-Object { $_.Groups[1].Value }
if ($ids.Count -ne 17) { throw 'Kiểm tra lại vị trí K33–K37 trong PUBLIC_TASKS.md' }
$pick = foreach ($id in $ids) { '--task'; $id }
& $py -B -m unittest discover -s local_eval
& $py -B -m unittest discover -s tests
$jobs = foreach ($part in @('labels','rest','retry1','retry2','retry3')) {
    '--job'; "$root/operations-v060-$part/jobs/public"
}
& $py -B local_eval/track2 local score @pick --job "$root/operations-audit-baseline/jobs/public" --name "audit-$tag"
& $py -B local_eval/track2 local score @pick --latest-completed @jobs --name "merged-$tag"

$old = "$root/operations-v0471-baseline/agent-src/personal_harness"
$src = "$root/operations-v060-labels/agent-src/personal_harness"
& $py -B local_eval/track2 local run @pick -n 2 --agent-source $old --name "baseline-$tag"
& $py -B local_eval/track2 local run @pick -n 2 --agent-source $src --name "run-$tag"
$report = Get-Content "$root/run-$tag/score.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$todo = foreach ($t in $report.tasks) { if ($t.score -ne 1) { '--task'; $t.task } }
if ($todo) {
    & $py -B local_eval/track2 local run @todo -n 2 --agent-source $src --name "retry-$tag"
    & $py -B local_eval/track2 local score @pick --latest-completed --job "$root/run-$tag/jobs/public" --job "$root/retry-$tag/jobs/public" --name "combined-$tag"
}
foreach ($model in 'v-flash','v-swift','v-pro') {
    & $py -B local_eval/track2 local run --task d3.don-thu-muc-chung.s0102 -n 1 --model $model --agent-source "$root/operations-v049-failed/agent-src/personal_harness" --name "date-$model-$tag"
}
## 2026-12-28 · K13 · Xét báo giá nhà cung cấp qua desktop ảo

K13 tăng từ **0/2 (0%)** lên **2/2 (100%)**. Cả hai task đạt 1 trong job `k13-v210-evaluation` trên harness 0.210.0, snapshot `bb9a26b7daf0b7ca8916245a669c90bf5eca3ec2667477b398bec05320a256a1`, `-n 1`, `max_turns=48`, `desktop_trace_frames=true` và cấu hình gateway mặc định. Mỗi trial lưu đúng một thư, một sự kiện gửi tương ứng và báo cáo JSON. [Điểm baseline](../../.harness-runs/local/k13-v208-baseline-combined/score.json) · [Điểm cuối](../../.harness-runs/local/k13-v210-evaluation/score.json)

Phạm vi gồm `d5.chon-nha-cung-cap.s0101` và `d5.chon-nha-cung-cap.s0103`. Mỗi task cần đọc thư yêu cầu, quy chế PDF và ảnh báo giá, tính giá giao đủ theo từng kho, gửi đúng một thư tờ trình và lưu JSON. Bộ chấm host đối chiếu JSON, toàn bộ diff ứng dụng và nhật ký desktop. Cả hai bản tham chiếu có đúng một thư gửi và một sự kiện gửi thư. `s0101` có một báo giá không đạt điều kiện, còn `s0103` có danh sách loại rỗng. Các báo giá hợp lệ có giá cao hơn được giữ ngoài danh sách loại.

Bộ chấm tự chấm ground truth đạt 2/2. Fixture kiểm nội dung tương đương khi đổi dấu phân cách hàng nghìn, thứ tự mã bị loại, ID và thời điểm gửi. Các ca âm tính gồm sai người nhận hoặc mã thư gốc, thiếu dấu tiếng Việt, sai tổng, thư trùng, loại thêm báo giá, thiếu nhật ký và thiếu artifact. Cả 51 kiểm thử host đều qua. [Tự kiểm ground truth](../../.harness-runs/local/k13-reference-check/score.json) · [Kiểm thử host](../../.harness-runs/local/k13-host-tests.log)

Baseline dùng snapshot hiện tại 0.208.0 từ K12, SHA-256 `db88e4ee37fc7484ee606d25dc7bac1d33cec4c3287fcb9b0a2b2454f55dc833`, `max_turns=48`, `desktop_trace_frames=true` và điều phối gateway mặc định. Cả hai task được chọn trong cùng job Harbor với `-n 2`. [Log baseline](../../.harness-runs/local/k13-v208-baseline.log)

Docker hết dải subnet khi dựng cả hai trial ở `-n 2`. Chạy lại cả hai trong cùng job `-n 1` với snapshot và tùy chọn giữ nguyên. Baseline gộp bằng `--latest-completed` đạt **0/2 (0%)**. [Điểm baseline](../../.harness-runs/local/k13-v208-baseline-combined/score.json)

| Task | Điểm baseline → cuối | Pha agent (giây) | Yêu cầu | Token |
| --- | ---: | ---: | ---: | ---: |
| `d5.chon-nha-cung-cap.s0101` ([baseline](../../.harness-runs/local/k13-v208-baseline-retry/jobs/public/d5.chon-nha-cung-cap.s0101__zPp4dRP/agent/trajectory.json), [cuối](../../.harness-runs/local/k13-v210-evaluation/jobs/public/d5.chon-nha-cung-cap.s0101__aF5Tpxx/agent/trajectory.json)) | 0 → 1 | 425,236 → 139,654 | 48 → 7 | 764.159 → 95.454 |
| `d5.chon-nha-cung-cap.s0103` ([baseline](../../.harness-runs/local/k13-v208-baseline-retry/jobs/public/d5.chon-nha-cung-cap.s0103__D9xKCvU/agent/trajectory.json), [cuối](../../.harness-runs/local/k13-v210-evaluation/jobs/public/d5.chon-nha-cung-cap.s0103__QkqZUMi/agent/trajectory.json)) | 0 → 1 | 314,798 → 88,239 | 45 → 2 | 682.414 → 24.237 |

Tổng pha agent giảm từ 740,034 xuống 227,893 giây. Số yêu cầu giảm từ 93 xuống 9, số token từ 1.446.573 xuống 119.691, và thời gian chờ quota từ 43,789 xuống 0,008 giây. Hai mốc đều có 0 lỗi API, 0 lỗi 429, 0 timeout API và 0 retry gateway. Job baseline dựng lỗi mất 96,472 giây. Job baseline tuần tự mất 890,869 giây và job cuối mất 372,034 giây.

| Model qua gateway | Yêu cầu baseline | Token baseline | Yêu cầu cuối | Token cuối |
| --- | ---: | ---: | ---: | ---: |
| V Swift | 38 | 560.137 | 8 | 105.825 |
| V Flash | 39 | 637.081 | 1 | 13.866 |
| V Pro | 16 | 249.355 | 0 | 0 |

Giữ điều phối hiện có với V Swift ban đầu. Trajectory ghi model và lý do điều phối từng yêu cầu. Lỗi được đối chiếu về nguồn ảnh, mã báo giá và biểu mẫu. Đối chứng cũ 0.28.0 có snapshot khác và một trial thiếu OCR, nên chỉ dùng làm lịch sử. [Đối chứng cũ](#2026-12-26--desktop-ảo-k10k13)

`s0101` có JSON đúng ở cuối, chưa gửi tờ trình. Agent mở lại PDF và dò nút Trả lời ở chi tiết dù form nằm dưới danh sách thư. `s0103` mở form từ nút Trả lời ở chi tiết, ghi đúng tổng nhưng thêm hậu tố tên công ty vào mã trên cả thư và JSON. Bộ chấm chạy cùng rubric `8cb692f9ac1ebd01e4bb8bcc6daac86c6fbd83c3bdb6447ee0d8055ad57120df`, quy tắc desktop `a0fe459fb402c4ecccf217db8815d70e645e34d1525a20c0591b0f0a83c6f514` và manifest ground truth `69a0ad33dc15c41d64bec0cea94f45cfd93f3313d2d837a0946c6be7edb05a68`.

0.209.0 thử ghép mã thư, người gửi, loại tệp và chủ đề từ danh sách desktop. Harness mở quy chế từ thư yêu cầu, giữ ảnh báo giá theo mã in trên tiêu đề chứng từ, ghi JSON rồi soạn thư từ kết quả. Bố cục có hộp Trả lời dùng mã thư đã điền sẵn. Bố cục có khối soạn dưới danh sách điền đủ bốn trường. Mỗi lần thu nguồn và thao tác soạn ghi bằng chứng vào trajectory.

`s0101` trên 0.209.0 vẫn đạt 0 sau 363,433 giây, 48 yêu cầu và 749.687 token. OCR thấy hai nhãn Thư ở thanh bên và tiêu đề nên bộ nhận diện bỏ qua danh sách. `s0103` nhận diện được thư yêu cầu nhưng ảnh chi tiết đầu bỏ sót liên kết PDF, dù tên tệp có trong danh sách. 0.210.0 giới hạn tiêu đề theo vị trí cột mã thư và dùng tên tệp đã thấy ở hàng thư để tìm lại liên kết trên chi tiết. Phát lại baseline xác nhận nhận diện đủ bốn và hai báo giá tương ứng. [Trajectory s0101 trên 0.209.0](../../.harness-runs/local/k13-v209-evaluation/jobs/public/d5.chon-nha-cung-cap.s0101__R7pP9MQ/agent/trajectory.json) · [Trajectory s0103](../../.harness-runs/local/k13-v209-evaluation/jobs/public/d5.chon-nha-cung-cap.s0103__ZpcyA7C/agent/trajectory.json)

Job 0.209.0 đạt **0/2**. `s0103` mất 388,682 giây, 48 yêu cầu và 781.770 token. Agent thấy dấu xác nhận ký và đóng dấu nhưng suy ra thiếu chữ ký riêng rồi ghi sai JSON và nội dung thư. 0.210.0 yêu cầu đọc nguyên văn phần xác nhận trên ảnh, giữ ảnh phóng theo mã báo giá, kiểm mã đề xuất trước khi soạn, và đối chiếu những ngày hết hiệu lực đọc được đầy đủ. [Điểm 0.209.0](../../.harness-runs/local/k13-v209-evaluation/score.json)

`s0101` trên 0.210.0 đã đạt **1 điểm** trong 139,654 giây, 7 yêu cầu, 95.454 token. Harness đọc bốn ảnh báo giá, ghi đúng JSON và điền đủ bốn trường. OCR ở lượt xem nháp làm thiếu một chữ cuối trong tên miền, nên harness chuyển bước xác nhận cho agent. Agent kiểm trang xem trước, gửi đúng một thư và đọc lại hộp thư đã gửi. [Trajectory s0101 trên 0.210.0](../../.harness-runs/local/k13-v210-evaluation/jobs/public/d5.chon-nha-cung-cap.s0101__aF5Tpxx/agent/trajectory.json)

`s0103` đọc hai báo giá. Sau khi ghi JSON, harness mở hộp Trả lời từ đúng thư yêu cầu, điền nội dung báo cáo, kiểm người nhận và mã thư gốc trên bản nháp rồi gửi. Ứng dụng xác nhận đã lưu và bộ chấm host xác nhận một thư đúng. [Trajectory s0103](../../.harness-runs/local/k13-v210-evaluation/jobs/public/d5.chon-nha-cung-cap.s0103__QkqZUMi/agent/trajectory.json)

Mã K13 thay đổi ở `src/personal_harness/desktop_quotations.py`, `minimal_harness.py`, `remote_desktop.py`, thêm `tests/test_desktop_quotations.py` và mở rộng `local_eval/test_desktop.py`. Cập nhật `PUBLIC_TASKS.md` và báo cáo này. Qua 394 kiểm thử runtime và 51 kiểm thử host. [Kiểm thử runtime](../../.harness-runs/local/k13-v210-workspace-tests.log) · [Kiểm thử host](../../.harness-runs/local/k13-host-tests.log)

Ca hồi quy `d5.cap-nhat-thong-tin-khach.s0100` của K12 giữ **1 → 1** trên snapshot 0.210.0. Ca này đi qua đọc màn hình, nhận diện ô soạn, điền tiếng Việt, gửi thư và đối chiếu JSON. Pha agent mất 321,368 giây, 33 yêu cầu, 565.143 token và 10,131 giây chờ quota, với 0 lỗi 429, 0 timeout API và 0 retry gateway. Lần gọi CLI đầu không dựng trial vì lỗi đường dẫn tương đối trong WSL. Lần gọi lại bằng đường dẫn tuyệt đối cho kết quả hồi quy. [Mốc K12](../../.harness-runs/local/k12-v208-evaluation/score.json) · [Điểm hồi quy](../../.harness-runs/local/k13-v210-k12-regression/score.json) · [Trajectory hồi quy](../../.harness-runs/local/k13-v210-k12-regression/jobs/public/d5.cap-nhat-thong-tin-khach.s010__zq7c9Jj/agent/trajectory.json)

Hai trial cuối đều dưới 600 giây. Hiệu năng chạy hai container đồng thời chưa được đo trên bản cuối vì Docker hết subnet ở baseline. Hồi quy Harbor giới hạn ở một luồng desktop dùng chung, các luồng khác được kiểm bằng bộ test runtime.

### Tái lập K13

Chạy từ gốc repo trong Bash với môi trường Python của Track 2. Dùng đường dẫn tuyệt đối đến CLI và xác lập lại thư mục repo trước mỗi job khi chạy liên tiếp trong WSL.

```bash
repo="$PWD"
cli="$repo/local_eval/track2"
runs="$repo/.harness-runs/local"
baseline="$runs/k12-v208-evaluation/agent-src/personal_harness"
tasks=(--task d5.chon-nha-cung-cap.s0101 --task d5.chon-nha-cung-cap.s0103)
options=(--ak max_turns=48 --ak desktop_trace_frames=true)
python "$cli" local score --job "$repo/ground-truth/public/job" "${tasks[@]}" --name k13-reproduce-reference
cd -- "$repo"
python "$cli" local run -n 2 "${options[@]}" --agent-source "$baseline" \
  "${tasks[@]}" --name k13-reproduce-baseline
# Chạy tuần tự các trial thiếu điểm nếu gặp lỗi dựng subnet như job đầu.
cd -- "$repo"
python "$cli" local run -n 1 "${options[@]}" --agent-source "$baseline" \
  "${tasks[@]}" --name k13-reproduce-baseline-retry
cd -- "$repo"
python "$cli" local score --latest-completed "${tasks[@]}" --name k13-reproduce-baseline-combined \
  --job "$runs/k13-reproduce-baseline/jobs/public" --job "$runs/k13-reproduce-baseline-retry/jobs/public"

final="$runs/k13-v210-evaluation/agent-src/personal_harness"
cd -- "$repo"
python "$cli" local run -n 1 "${options[@]}" --agent-source "$final" \
  "${tasks[@]}" --name k13-reproduce-final
cd -- "$repo"
python "$cli" local run -n 1 "${options[@]}" --agent-source "$final" \
  --task d5.cap-nhat-thong-tin-khach.s0100 --name k13-reproduce-k12-regression
cd -- "$repo"
PYTHONPATH=src python -m unittest discover -s tests -q
python -m unittest discover -s local_eval -q
```

## 2026-12-28 · K12 · Cập nhật hồ sơ khách hàng qua desktop ảo

K12 tăng từ **0/2 (0%)** lên **2/2 (100%)**. Cả hai task đạt 1 trong job `k12-v208-evaluation` trên harness 0.208.0, snapshot `db88e4ee37fc7484ee606d25dc7bac1d33cec4c3287fcb9b0a2b2454f55dc833`, `-n 1`, `max_turns=48` và `desktop_trace_frames=true`. Bộ chấm xác nhận toàn bộ thay đổi trong ứng dụng, JSON và nhật ký desktop. [Điểm baseline](../../.harness-runs/local/k12-v199-baseline-combined/score.json) · [Điểm cuối](../../.harness-runs/local/k12-v208-evaluation/score.json)

| Task | Baseline | Cuối | Pha agent cuối (giây) | Yêu cầu cuối | Token vào và ra cuối |
| --- | ---: | ---: | ---: | ---: | ---: |
| [`d5.cap-nhat-thong-tin-khach.s0100`](../../.harness-runs/local/k12-v208-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__kmPUoxH/agent/trajectory.json) | 0 | 1 | 412,614 | 38 | 667.555 |
| [`d5.cap-nhat-thong-tin-khach.s0102`](../../.harness-runs/local/k12-v208-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__tdBXRs6/agent/trajectory.json) | 0 | 1 | 401,466 | 48 | 837.913 |

Pha agent cuối cộng 814,080 giây, 86 yêu cầu, 1.505.468 token và 58,954 giây chờ quota. Job Harbor mất 919,578 giây tính cả pha dựng và thu artifact. Mỗi trial dưới ngân sách 600 giây. Cả hai mốc chấm có 0 lỗi API, 0 lỗi 429, 0 timeout API và 0 retry gateway. Chỉ số chuẩn bị OCR ở các lượt chẩn đoán được ghi riêng.

| Model qua gateway | Yêu cầu baseline | Token baseline | Yêu cầu cuối | Token cuối |
| --- | ---: | ---: | ---: | ---: |
| V Swift | 42 | 580.846 | 35 | 580.658 |
| V Flash | 44 | 639.509 | 36 | 661.926 |
| V Pro | 10 | 156.562 | 15 | 262.884 |

Hai mốc giữ cùng cấu hình gateway mặc định và V Swift ban đầu. Trajectory ghi model và lý do điều phối theo từng yêu cầu. Bằng chứng lỗi đến từ ảnh nguồn chưa có ở lượt ghi báo cáo, sự cố chuẩn bị OCR và thứ tự thao tác trên form. Giữ routing hiện có, không dùng kết quả đối chứng model của nhóm khác.

`s0100` nhận ba ảnh giấy chứng nhận ngay ở lượt ghi JSON. Harness chặn các lần sửa riêng nội dung khi thiếu căn cứ về ô đích. Bộ chấm xác nhận ba thư, một phiếu đóng và đúng bốn dòng nhật ký nghiệp vụ. `s0102` dùng lô tọa độ thủ công, đọc lại hai thư, lưu hai phản hồi và đóng đúng hai phiếu. Lượt ghi JSON cuối đã sửa dấu địa chỉ. Bộ chấm xác nhận cả hai thư và hai quyết định đã lưu. [Diff s0100](../../.harness-runs/local/k12-v208-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__kmPUoxH/artifacts/out/db_diff.jsonl) · [Diff s0102](../../.harness-runs/local/k12-v208-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__tdBXRs6/artifacts/out/db_diff.jsonl)

Mã runtime thay đổi gồm `src/personal_harness/container_reader.py`, `desktop_correspondence.py`, `minimal_harness.py` và `remote_desktop.py`. Thêm `tests/test_desktop_correspondence.py` và mở rộng fixture trong `local_eval/test_desktop.py`. Cập nhật danh mục `PUBLIC_TASKS.md` và báo cáo này.

Qua 386 kiểm thử runtime trên workspace đã đối chiếu snapshot, trong đó có 24 kiểm thử luồng phiếu và thư. Qua 51 kiểm thử host. Bản wheel dựng offline chứa đủ 19 tệp Python và từng tệp khớp byte với snapshot đã chấm. [Kiểm thử runtime](../../.harness-runs/local/k12-v208-workspace-tests.log) · [Kiểm thử bộ chấm host](../../.harness-runs/local/k12-host-tests.log)

Hồi quy `d6.han-muc-cong-no.s0100` của K11 giữ **1 → 1** trên chính snapshot 0.208.0. Ca này đi qua phần đọc màn hình, OCR, bấm điều khiển, đọc lại trạng thái và ghi JSON dùng chung. Trial mất 151,651 giây, 21 yêu cầu, 307.971 token và 7,285 giây chờ quota, với 0 lỗi 429, 0 timeout API và 0 retry gateway. [Mốc K11](../../.harness-runs/local/k11-v199-evaluation/score.json) · [Điểm hồi quy](../../.harness-runs/local/k12-v208-k11-regression/score.json) · [Trajectory hồi quy](../../.harness-runs/local/k12-v208-k11-regression/jobs/public/d6.han-muc-cong-no.s0100__RAQHKyE/agent/trajectory.json)

Ảnh hưởng trên Harbor ở mức đồng thời hai container vẫn chưa được đo cho bản cuối vì job baseline `-n 2` từng hết dải subnet. Các lượt sau dùng `-n 1`. Hồi quy Harbor giới hạn ở luồng desktop dùng chung đã chọn. Các luồng web, X11 và xử lý tệp được kiểm qua bộ test runtime.

Phạm vi gồm `d5.cap-nhat-thong-tin-khach.s0100` và `d5.cap-nhat-thong-tin-khach.s0102`. Bộ chấm đối chiếu thư gửi với người nhận và mã thư gốc, bốn dòng nhãn tiếng Việt, các phiếu đã đóng, nhật ký nghiệp vụ, JSON và nhật ký desktop. Ground truth tự chấm đạt 2/2. Bản tham chiếu `s0100` có ba thư và một lần đóng phiếu. Bản `s0102` có hai thư và hai lần đóng phiếu. Fixture kiểm nội dung tương đương sau khi đổi thứ tự, ID và thời điểm gửi, thư trùng, sai thư gốc, lý do hoặc người nhận, phiếu từ chối bị đóng, thay đổi ngoài phạm vi và bằng chứng thiếu. Bộ chấm host qua 51 kiểm thử. [Tự kiểm ground truth](../../.harness-runs/local/k12-reference-check/score.json) · [Kiểm thử host](../../.harness-runs/local/k12-host-tests.log)

Baseline lấy từ commit `43aa45046c7172cd34e6ffb118c39009de6d3464`, snapshot `09bf8a32572d20d194344c9b27084d6f90d435bb70be20cc089f0334d873cd3d`, `max_turns=48`, `desktop_trace_frames=true` và điều phối gateway mặc định. Job đầu chạy cả hai task với `-n 2`. Docker hết dải subnet khi dựng trial `s0100`, nên runner đã chạy lại trial thiếu điểm với `-n 1` trên cùng mã và tùy chọn. [Log baseline](../../.harness-runs/local/k12-v199-baseline.log)

Ảnh baseline `s0102` hiện hộp thư với cột người gửi, thời điểm nhận và tệp kèm, cùng phiếu hỗ trợ có mã doanh nghiệp, MST và trạng thái trên từng hàng. Hai thư đúng phạm vi mở được trực tiếp và hiện ngay ảnh chứng nhận trong chi tiết. Agent đã thấy hai ảnh nhưng mở lại cả hai nhiều lần trước khi chuyển sang nhập phản hồi. Hộp soạn ở dưới danh sách thư nên ảnh đầu chỉ có ba trường đầu. [Ảnh hộp thư](../../.harness-runs/local/k12-v199-baseline/jobs/public/d5.cap-nhat-thong-tin-khach.s010__7FT2M4y/agent/desktop-initial.png) · [Ảnh danh sách phiếu](../../.harness-runs/local/k12-v199-baseline/jobs/public/d5.cap-nhat-thong-tin-khach.s010__7FT2M4y/agent/desktop-002-01-01.png) · [Trajectory s0102](../../.harness-runs/local/k12-v199-baseline/jobs/public/d5.cap-nhat-thong-tin-khach.s010__7FT2M4y/agent/trajectory.json)

`s0102` đạt 0 sau 289,426 giây, 48 yêu cầu và 675.433 token. JSON đúng, nhưng diff và nhật ký nghiệp vụ chưa có lần gửi thư hoặc đóng phiếu nào. Pha agent ghi 27,807 giây chờ quota, 0 lỗi 429 và 0 timeout API. [Điểm job đầu](../../.harness-runs/local/k12-v199-baseline/score.json)

`s0100` dùng bố cục khác. Danh sách phiếu cắt bớt nội dung và MST, chỉ trang chi tiết cho thấy đủ. Trong lượt baseline chạy lại, agent bấm mã phiếu đầu rồi cố bấm các mã tiếp theo khi vẫn ở chi tiết. Hộp soạn có đủ bốn trường cùng nút Gửi trên một hàng, còn `s0102` dùng các hàng riêng trong khối Soạn thư. [Hộp thư s0100](../../.harness-runs/local/k12-v199-baseline-retry/jobs/public/d5.cap-nhat-thong-tin-khach.s010__sdtSePA/agent/desktop-initial.png) · [Danh sách phiếu s0100](../../.harness-runs/local/k12-v199-baseline-retry/jobs/public/d5.cap-nhat-thong-tin-khach.s010__sdtSePA/agent/desktop-001-01-01.png)

Baseline gộp **0/2 (0%)**. `s0100` đạt 0 sau 401,475 giây và 48 yêu cầu với 701.484 token. JSON thiếu dữ liệu đối chiếu và chưa có quyết định hay thư gửi nào được lưu. Chấm bằng `--latest-completed` để giữ lượt lỗi dựng và chọn các trial đã hoàn tất trên cùng cấu hình. [Điểm baseline](../../.harness-runs/local/k12-v199-baseline-combined/score.json) · [Trajectory s0100](../../.harness-runs/local/k12-v199-baseline-retry/jobs/public/d5.cap-nhat-thong-tin-khach.s010__sdtSePA/agent/trajectory.json)

Baseline cộng 690,901 giây pha agent, 96 yêu cầu, 1.376.917 token và 27,843 giây chờ quota. V Swift dùng 42 yêu cầu và 580.846 token, V Flash dùng 44 yêu cầu và 639.509 token, V Pro dùng 10 yêu cầu và 156.562 token. Không ghi nhận lỗi API, 429, timeout request hoặc retry gateway. Mốc chấm dùng rubric `8cb692f9ac1ebd01e4bb8bcc6daac86c6fbd83c3bdb6447ee0d8055ad57120df`, quy tắc desktop `a0fe459fb402c4ecccf217db8815d70e645e34d1525a20c0591b0f0a83c6f514` và manifest ground truth `69a0ad33dc15c41d64bec0cea94f45cfd93f3313d2d837a0946c6be7edb05a68`.

0.200.0 thử đọc liên tiếp các phiếu và thư từ cùng một danh sách đã thấy. Công cụ kiểm mã ở tiêu đề chi tiết và xác nhận tiêu đề danh sách sau mỗi lần quay lại. Harness giữ OCR cùng đường dẫn ảnh theo mã để agent đọc lại dấu và địa chỉ, rồi gợi ý điểm nhập đầu tiên nếu nhận diện đủ bốn ô soạn thư. Phát lại trajectory baseline nhận diện được sáu lô bấm liên tiếp ở `s0100` và một lượt đọc nhiều thư ở `s0102`.

Trên `s0100`, 0.200.0 mở ba liên kết thư trong một lô nhưng một vị trí OCR gộp mã thư với email cùng hàng. Agent vẫn mở lại các phiếu và dùng nhiều lượt dò tọa độ ô soạn. Trial dừng sau 317,706 giây, 35 yêu cầu, với một phiếu đã đóng, thiếu ba thư và JSON. Bản 0.201.0 thử lấy phạm vi từ hàng phiếu đang mở có mô tả hồ sơ hiện có, nối thư theo mã khách và giờ nhận, đọc vùng mã ở cột đầu và kiểm cùng mã trên ảnh chi tiết. Phát lại dữ liệu OCR nhận diện đúng ba và hai phiếu cùng các thư mới nhất tương ứng. Bản này còn dò điều khiển ngay trong vùng soạn để bảng thư phía trên không chiếm giới hạn nhận diện, tách bước xem nháp khi gặp lệnh nhập và gửi trong cùng lô, và yêu cầu ghi JSON sớm khi đủ ảnh hồ sơ và giấy chứng nhận. [Trajectory s0100 trên 0.200.0](../../.harness-runs/local/k12-v200-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__ouU3pvE/agent/trajectory.json)

`s0102` trên 0.200.0 xác minh cả hai tiêu đề chi tiết thư trong một lô, rồi mất lượt thử tọa độ và mã ngắn trong menu trạng thái. Sau 346,672 giây và 48 yêu cầu, JSON đúng, còn thiếu cả hai thư và hai lần đóng phiếu. 0.201.0 giữ các mã trạng thái từ chú thích trên danh sách để dùng khi mở chi tiết. [Điểm 0.200.0](../../.harness-runs/local/k12-v200-evaluation/score.json) · [Trajectory s0102](../../.harness-runs/local/k12-v200-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__ZCBk948/agent/trajectory.json)

Trong `s0100` trên 0.201.0, harness mở đúng ba phiếu và ba thư trong hai lô đọc rồi ghi JSON ở yêu cầu thứ ba. Agent gửi được thư đầu và thấy mã thư gốc trong bảng đã gửi. Sau khi thêm hàng thư, tọa độ nút gửi thay đổi. Nhận diện vùng soạn mới thấy đủ các ô nhưng bỏ sót nút Gửi rộng 39 pixel. 0.202.0 thử đọc nút nhỏ trong vùng soạn, chọn tọa độ người nhận từ ảnh mới, và lưu bằng chứng đọc lại dòng đã gửi theo mã thư gốc. Phát lại điểm ảnh của `s0100` nhận diện được viền nút chỉ khi bật phạm vi nút nhỏ. [Trajectory s0100 trên 0.201.0](../../.harness-runs/local/k12-v201-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__2QPeDoN/agent/trajectory.json)

0.201.0 đạt **0/2**. `s0100` ghi đúng JSON, đóng đúng phiếu, gửi một thư đúng và một thư bị điền nhầm nội dung vào ô mã thư trả lời. Trial dừng sau 463,314 giây và 48 yêu cầu. `s0102` dừng sau 72,947 giây và 7 yêu cầu, ghi địa chỉ mất dấu tiếng Việt, chưa gửi thư hay đóng phiếu. 0.202.0 thử đưa ảnh phóng giấy chứng nhận vào lượt ghi JSON, sửa vị trí ô theo bố cục đã nhận diện và nhắc tiếp tục thao tác nếu model dừng khi còn thư chưa có bằng chứng gửi. [Điểm 0.201.0](../../.harness-runs/local/k12-v201-evaluation/score.json) · [Trajectory s0102](../../.harness-runs/local/k12-v201-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__u8Udv6H/agent/trajectory.json)

`s0100` trên 0.202.0 ghi đúng JSON và gửi đúng ba thư. Bộ chấm còn thiếu lần đóng phiếu được chấp nhận. Trial có 480,537 giây pha agent và 32 yêu cầu. 0.203.0 thử lập các thao tác còn thiếu từ JSON đã ghi, cùng mã phiếu, mã thư mới nhất và người gửi đã thấy. Khi bảng hoặc chi tiết đúng mã đang mở, harness hỗ trợ bấm nút đóng hoặc chọn mã ngắn từ chú thích rồi Lưu. Bản thử giữ trạng thái soạn và các mã đã thấy trong hộp thư gửi để tránh thao tác lại. Phát lại ảnh cả hai biến thể xác nhận nút đóng ở chi tiết và ô trạng thái ở cùng hàng với mã phiếu. [Trajectory s0100 trên 0.202.0](../../.harness-runs/local/k12-v202-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__BvupFHz/agent/trajectory.json)

`s0102` trên 0.202.0 gặp timeout trong `apt-get update` ở bước chuẩn bị OCR. Desktop vẫn có ảnh nhưng không trả nhãn chữ, nên agent phải dùng tọa độ thủ công. Trial dừng sau 259,388 giây với 48 yêu cầu, JSON sai và chưa có thư hay phiếu đóng. Bản thử kế tiếp cho thử lại bước cập nhật gói một lần khi thiếu Tesseract và lần cập nhật đầu bị timeout. [Điểm 0.202.0](../../.harness-runs/local/k12-v202-evaluation/score.json) · [Trajectory s0102](../../.harness-runs/local/k12-v202-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__Ra3iax9/agent/trajectory.json)

`s0100` trên 0.203.0 gặp thêm lỗi chuẩn bị OCR và khôi phục qua lượt OCR ảnh sau đó. Sau khi thu đủ ảnh, yêu cầu ghi báo cáo gặp lỗi API. Agent chuyển sang gửi thư với trường tiêu đề, mã thư gốc và nội dung bị lệch. Trial đạt 0 sau 448,473 giây và 29 yêu cầu. 0.204.0 giữ yêu cầu ghi JSON qua tối đa ba lượt và kiểm người nhận, mã thư mới nhất, bốn dòng nội dung trước khi điền nháp. Ở `s0102`, lần đóng đầu trên bảng hiện thông báo lưu, nhưng OCR trả `no` ở cột trạng thái. Bản thử đối chiếu thông báo lưu một thay đổi với hàng đúng mã đã rời trạng thái mở. Bản này giữ ảnh giấy chứng nhận màu và OCR riêng dòng địa chỉ để hạn chế mất dấu. [Trajectory s0100 trên 0.203.0](../../.harness-runs/local/k12-v203-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__PHxd2Ge/agent/trajectory.json) · [Trajectory s0102](../../.harness-runs/local/k12-v203-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__rh84JTM/agent/trajectory.json)

0.203.0 kết thúc **0/2**. Riêng `s0102` gửi đủ hai thư và đóng đúng hai phiếu sau 453,982 giây pha agent và 43 yêu cầu. Một địa chỉ thiếu dấu trong cả JSON và thư, nên hai phần đối chiếu vẫn sai. [Điểm 0.203.0](../../.harness-runs/local/k12-v203-evaluation/score.json)

Trên 0.204.0, `s0100` gặp diễn biến OCR tương tự ngay sau khi dựng container. Cả lần cập nhật gói 20 giây và lần thử lại 30 giây đều hết giờ. Agent ghi đúng JSON ở lượt cuối nhưng chưa có thư hay phiếu đóng sau 406,266 giây và 48 yêu cầu. Bản 0.205.0 bỏ chỉ mục bản dịch mô tả gói và DEP-11 khi chuẩn bị OCR cho luồng soạn thư, cấp 48 giây cập nhật và 55 giây cài. Khi một trong hai bước hết giờ, công cụ có một lần thử lại trong ngân sách pha agent. Fixture mô phỏng lần cài hết giờ và kiểm đúng hai lần gọi có giới hạn. [Trajectory s0100 trên 0.204.0](../../.harness-runs/local/k12-v204-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__PSPcWod/agent/trajectory.json)

`s0102` đạt **1 điểm** trên 0.204.0 sau 231,974 giây, 20 yêu cầu và 305.189 token. Ảnh giấy chứng nhận phóng giữ được đủ dấu tiếng Việt. Harness lập kế hoạch hai thư và hai phiếu ngay sau khi ghi JSON, rồi dùng kết quả xác nhận tại danh sách để kết thúc sau hai lần lưu trạng thái. Sau lần cuộn đầu, OCR đọc sai tiêu đề Soạn thư nên agent nhập thủ công. [Điểm 0.204.0](../../.harness-runs/local/k12-v204-evaluation/score.json) · [Trajectory s0102 trên 0.204.0](../../.harness-runs/local/k12-v204-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__9kfdAiq/agent/trajectory.json)

0.205.0 chuẩn bị được OCR ngay ở ảnh đầu của `s0100`. Trial mở ba phiếu và ba giấy chứng nhận, gửi ba thư rồi đóng đúng phiếu. Một từ trong tên đường bị chép sai ở JSON và thư chấp nhận. Bộ chấm vì thế ghi 0 sau 472,438 giây pha agent, 25 yêu cầu, 363.947 token, 2 timeout API và 0 lỗi 429. Ảnh phóng chứa chữ đúng, nhưng OCR đọc lệch nhãn dòng địa chỉ nên chưa trích riêng dòng đó. 0.206.0 đọc lại dải ảnh chứa đúng một dòng khi nhãn tiếng Việt bị OCR sai nhẹ, rồi giữ ảnh phóng theo mã thư để gửi kèm ngay ở lượt lập báo cáo. Bản này còn kiểm vị trí bốn nhãn trường và thanh công cụ để nhận diện khối soạn dọc khi tiêu đề bị đọc sai. Phát lại OCR từ `s0102` và kiểm thử fixture xác nhận nhận diện được bốn ô và giữ đúng nguồn ảnh theo thư mới nhất. [Trajectory s0100 trên 0.205.0](../../.harness-runs/local/k12-v205-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__A89sFyu/agent/trajectory.json) · [Ảnh giấy chứng nhận](../../.harness-runs/local/k12-v205-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__A89sFyu/agent/desktop-002-01-04.png)

`s0102` trên 0.205.0 đạt **1 điểm** sau 279,486 giây, 23 yêu cầu và 351.537 token. Hai thư, hai lần đóng phiếu, nhật ký nghiệp vụ và JSON đều khớp. Job 0.205.0 đạt **1/2**. [Điểm 0.205.0](../../.harness-runs/local/k12-v205-evaluation/score.json) · [Trajectory s0102 trên 0.205.0](../../.harness-runs/local/k12-v205-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__ewWM6xg/agent/trajectory.json)

Trên 0.206.0, `s0100` ghi đúng JSON khi thấy ba ảnh phóng ở lượt lập báo cáo. Cả ba thư và trạng thái phiếu đều khớp. Khi mở lại chi tiết, giao diện vẫn có nút Đóng yêu cầu dù trạng thái đã đóng. Agent bấm lần hai làm phát sinh một dòng `ticket.close` dư. Trial đạt 0 sau 294,310 giây, 26 yêu cầu và 440.197 token. Bản 0.207.0 giữ mã phiếu đã đọc lại trạng thái đóng và chặn nút đóng trên đúng chi tiết ấy. Phát lại các bước 18, 23 và 24 xác nhận cho qua lần đóng đầu, chặn lần thứ hai và giữ điều hướng. [Trajectory s0100 trên 0.206.0](../../.harness-runs/local/k12-v206-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__YkRMhkB/agent/trajectory.json) · [Diff ứng dụng](../../.harness-runs/local/k12-v206-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__YkRMhkB/artifacts/out/db_diff.jsonl)

`s0102` trên 0.206.0 đạt **1 điểm** trong 159,526 giây pha agent, 22 yêu cầu và 329.589 token. Job 0.206.0 đạt **1/2**. [Điểm 0.206.0](../../.harness-runs/local/k12-v206-evaluation/score.json) · [Trajectory s0102 trên 0.206.0](../../.harness-runs/local/k12-v206-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__wLPeAR8/agent/trajectory.json)

`s0100` trên 0.207.0 ghi đúng JSON và chỉ ghi một lần đóng phiếu. Trial đạt 0 sau 313,748 giây và 26 yêu cầu vì hai lượt sửa nháp đã nhập nội dung bốn dòng vào ô mã thư gốc rồi gửi. Bản 0.208.0 chỉ xử lý lượt sửa riêng nội dung khi ảnh hiện tại xác nhận đúng ô. Khi đã xác định được đích, công cụ chuyển tọa độ sai về đúng ô và dừng trước gửi để đọc lại. Phát lại hai lượt có lỗi đều bị chặn. Fixture kiểm chặn khi thiếu căn cứ, đặt lại tọa độ khi đủ căn cứ và tách bước sửa khỏi bước gửi. [Trajectory s0100 trên 0.207.0](../../.harness-runs/local/k12-v207-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__AB77NsY/agent/trajectory.json)

`s0102` trên 0.207.0 đạt **1 điểm** sau 159,403 giây, 19 yêu cầu và 290.589 token. Job 0.207.0 đạt **1/2**. [Điểm 0.207.0](../../.harness-runs/local/k12-v207-evaluation/score.json) · [Trajectory s0102 trên 0.207.0](../../.harness-runs/local/k12-v207-evaluation/jobs/public/d5.cap-nhat-thong-tin-khach.s010__yKQcbY6/agent/trajectory.json)

### Tái lập K12

Chạy từ gốc repo bằng Bash trong môi trường Python của Track 2.

```bash
runs=.harness-runs/local
baseline="$runs/k12-v199-baseline/agent-src/personal_harness"
tasks=(--task d5.cap-nhat-thong-tin-khach.s0100 --task d5.cap-nhat-thong-tin-khach.s0102)
options=(--ak max_turns=48 --ak desktop_trace_frames=true)
python local_eval/track2 local score --job ground-truth/public/job "${tasks[@]}" --name k12-reproduce-reference
python local_eval/track2 local run -n 2 "${options[@]}" --agent-source "$baseline" \
  "${tasks[@]}" --name k12-reproduce-baseline
# Nếu s0100 thiếu điểm vì lỗi subnet như job đầu, chạy lại đúng task này.
python local_eval/track2 local run -n 1 "${options[@]}" --agent-source "$baseline" \
  --task d5.cap-nhat-thong-tin-khach.s0100 --name k12-reproduce-baseline-retry
python local_eval/track2 local score --latest-completed "${tasks[@]}" --name k12-reproduce-baseline-combined \
  --job "$runs/k12-reproduce-baseline/jobs/public" --job "$runs/k12-reproduce-baseline-retry/jobs/public"

final="$runs/k12-v208-evaluation/agent-src/personal_harness"
python local_eval/track2 local run -n 1 "${options[@]}" --agent-source "$final" \
  "${tasks[@]}" --name k12-reproduce-final
python local_eval/track2 local run -n 1 "${options[@]}" --agent-source "$final" \
  --task d6.han-muc-cong-no.s0100 --name k12-reproduce-k11-regression
PYTHONPATH=src python -m unittest discover -s tests -q
python -m unittest discover -s local_eval -q
```

## 2026-12-28 · K11 · Xét hạn mức công nợ qua desktop ảo

K11 tăng từ **0/2 (0%)** lên **2/2 (100%)**. Job `k11-v199-evaluation` chạy cả hai task trên snapshot `09bf8a32572d20d194344c9b27084d6f90d435bb70be20cc089f0334d873cd3d`, `-n 1`, `max_turns=48`, `desktop_trace_frames=true` và cấu hình model mặc định với V Swift ban đầu. Bộ chấm xác nhận toàn bộ diff ứng dụng, JSON và nhật ký desktop của từng task. [Điểm baseline](../../.harness-runs/local/k11-v188-baseline-combined/score.json) · [Điểm cuối](../../.harness-runs/local/k11-v199-evaluation/score.json)

| Task | Baseline 0.188.0 | Cuối `v199` | Pha agent cuối (giây) | Yêu cầu cuối | Token vào và ra cuối |
| --- | ---: | ---: | ---: | ---: | ---: |
| [`d6.han-muc-cong-no.s0100`](../../.harness-runs/local/k11-v199-evaluation/jobs/public/d6.han-muc-cong-no.s0100__JgyxyL9/agent/trajectory.json) | 0 | 1 | 153,262 | 21 | 301.320 |
| [`d6.han-muc-cong-no.s0113`](../../.harness-runs/local/k11-v199-evaluation/jobs/public/d6.han-muc-cong-no.s0113__JYJxmPa/agent/trajectory.json) | 0 | 1 | 331,777 | 42 | 748.151 |

Pha agent cuối cộng lại mất 485,039 giây, với 63 yêu cầu, 1.049.471 token và 32,501 giây chờ quota. Harbor mất 637,109 giây cho cả job, tính cả pha dựng và thu artifact. Baseline chấm 562,858 giây pha agent, 80 yêu cầu và 1.079.997 token trong job `-n 1` dài 618,984 giây. Cả hai mốc ghi 0 lỗi API, 0 lỗi 429, 0 timeout API và 0 retry gateway. Mỗi trial cuối dưới ngân sách 600 giây pha agent.

| Model qua gateway | Yêu cầu baseline | Token baseline | Yêu cầu cuối | Token cuối |
| --- | ---: | ---: | ---: | ---: |
| V Swift | 36 | 473.336 | 25 | 403.750 |
| V Flash | 35 | 481.885 | 27 | 447.602 |
| V Pro | 9 | 124.776 | 11 | 198.119 |

Giữ điều phối model mặc định. Trajectory ghi `model_route` và model ở từng yêu cầu. Cùng V Flash có thể trả cả phản hồi bị cắt và phép tính đúng. V Flash và V Pro cùng phát sinh mảng nguồn dưới dạng chuỗi. Bản sửa xử lý đối số và các bước desktop nên chưa có giả thuyết còn lại cần pin riêng ba model. Kết quả đối chứng của K10 dùng luồng và snapshot khác nên không dùng cho K11.

Hai trial cuối đọc quy chế PDF, thu ảnh hồ sơ và các bảng nguồn cho hai khách mỗi biến thể, đối chiếu dư nợ theo giờ đặt, lưu hai lần duyệt cùng một lần từ chối và ghi lại JSON. `s0100` đọc lại trạng thái sau khi hộp thoại đóng. `s0113` đọc trang xem trước và trạng thái sau xác nhận. Cả hai kiểu giao diện đều dùng hạn mức đọc từ hồ sơ và tính đúng trường hợp bằng hạn mức.

Phạm vi có hai task `d6.han-muc-cong-no.s0100` và `d6.han-muc-cong-no.s0113`. Bộ chấm `desktop` đối chiếu báo cáo JSON, toàn bộ diff ứng dụng và nhật ký desktop. Ground truth tự chấm đạt 2/2. Mỗi bản tham chiếu có ba quyết định trên hàng đợi và ba dòng nhật ký nghiệp vụ. Fixture kiểm báo cáo tương đương, sai mã lý do, thiếu nhật ký, đơn ngoài hàng đợi và thay đổi ngoài phạm vi ở khách hàng, hóa đơn hoặc khoản thu. Rubric `8cb692f9ac1ebd01e4bb8bcc6daac86c6fbd83c3bdb6447ee0d8055ad57120df`, quy tắc desktop `a0fe459fb402c4ecccf217db8815d70e645e34d1525a20c0591b0f0a83c6f514` và manifest ground truth `69a0ad33dc15c41d64bec0cea94f45cfd93f3313d2d837a0946c6be7edb05a68`. [Tự kiểm ground truth](../../.harness-runs/local/k11-reference-check/score.json)

Các số 0.197.0, 0.198.0 và 0.199.0 trong phần này tương ứng nhãn thử nghiệm `v197`, `v198` và `v199`. Các snapshot đó cùng khai báo `MinimalAgent.version()` là `0.196.0`. Dùng SHA-256 của snapshot trong `score.json` để xác định mã nguồn đã chạy.

Job baseline đầu chọn cả hai task ở `-n 2` trên snapshot 0.188.0 `bfd85be805afc69a3ea4bb9315d068517f50caa1973b1e9aef8bf9622887d444`, với cấu hình model mặc định, `max_turns=40` và `desktop_trace_frames=true`. Docker báo hết dải subnet khi dựng nên hai trial thiếu điểm. Lượt baseline chạy lại dùng `-n 1` với cùng snapshot và tùy chọn. [Job đầu](../../.harness-runs/local/k11-v188-baseline/score.json)

Baseline gộp đạt **0/2 (0%)**. `s0100` mất 309,169 giây, 40 yêu cầu và 537.929 token, chưa lưu quyết định hay JSON. `s0113` mất 253,689 giây, 40 yêu cầu và 542.068 token, lưu đúng một trong ba quyết định và ghi JSON thiếu hoặc sai. Hai lượt có 4,553 giây chờ quota, 0 lỗi 429, 0 timeout và 0 retry gateway. [Điểm baseline](../../.harness-runs/local/k11-v188-baseline-combined/score.json)

Trong `s0100`, OCR thấy tên tệp và mã đơn nhưng `click_link` trả 0 vị trí do liên kết màu xanh ngọc. Trên ảnh đầu, màu đó chiếm ít nhất 91% chiều dài nét gạch chân của liên kết PDF, đơn và khách hàng đã kiểm tra. 0.191.0 nhận diện thêm nét gạch chân xanh ngọc, giữ kiểm tra độ dài nét để loại chữ tĩnh. Với `s0113`, agent dùng nhiều lượt thử bộ lọc dù có liên kết hàng đợi, sau đó lặp giữa trang khách, hóa đơn và khoản thu. Prompt ưu tiên liên kết hàng đợi và các liên kết tra cứu đã lọc từ hồ sơ khách. Trajectory cho thấy hai biến thể có quy tắc quá hạn khác nhau, nên agent phải lấy đủ điều khoản từ PDF đã mở. [Trajectory s0100](../../.harness-runs/local/k11-v188-baseline-retry/jobs/public/d6.han-muc-cong-no.s0100__uUgYmoZ/agent/trajectory.json) · [Trajectory s0113](../../.harness-runs/local/k11-v188-baseline-retry/jobs/public/d6.han-muc-cong-no.s0113__mFSNMLF/agent/trajectory.json)

Trong `s0100` trên 0.191.0, công cụ đã mở PDF theo tên, đọc được phần ưu tiên mã ở cuối trang và nhận các liên kết trong bảng. Agent vẫn bấm lệch nút hàng đợi và mở đơn ở trạng thái khác để khảo sát. Không có quyết định lưu cho task này. 0.192.0 thử mở sớm lối tắt đọc hàng đợi khi đề nêu rõ trạng thái và OCR xác nhận một liên kết hoặc điều khiển tương ứng nằm phía trên bảng. Nếu đã thấy các hàng khớp trạng thái hoặc có nhiều vị trí, công cụ giữ màn hình hiện tại. Phát lại ảnh 0.191.0 và baseline xác nhận tìm được đúng vị trí ở cả hai giao diện K11. Hai ảnh K10 không kích hoạt thao tác này. [Trajectory s0100 trên 0.191.0](../../.harness-runs/local/k11-v191-candidate/jobs/public/d6.han-muc-cong-no.s0100__mk38drp/agent/trajectory.json)

0.192.0 mở đúng hàng đợi ở cả hai trial. Với `s0113`, ảnh trước và sau cho thấy danh sách giảm từ 64 xuống 3 đơn. Sau 294,456 giây và 40 yêu cầu, trial lưu đúng hai quyết định đầu, thiếu quyết định thứ ba và mục duyệt trong JSON. Với `s0100`, agent dùng tọa độ của trang khách hàng sau khi đã vào trang hóa đơn, sau đó quay lại danh sách chung và lặp thao tác lọc. Trial đạt 0 sau 308,802 giây và 40 yêu cầu. [Điểm 0.192.0](../../.harness-runs/local/k11-v192-evaluation/score.json)

0.193.0 thử lấy hai trang nguồn chỉ đọc khi đã nhận diện mã khách, dòng hạn mức và liên kết đang thấy trên hồ sơ. Công cụ kiểm lại mã sau khi quay về, giữ ảnh theo khách và giảm thao tác điều hướng lặp. Khi quay lại danh sách chung, harness có thể mở lại hàng đợi đã định danh từ đề. Công cụ tính nhận riêng hóa đơn, khoản thu đã phân bổ, ngày xét, ngưỡng quá hạn và hạn mức áp dụng từ dữ liệu agent đọc. Kết quả có số dư từng hóa đơn và lũy kế theo giờ đặt. Harness giữ OCR của phần đầu và cuối PDF đã đọc qua các lượt điều hướng. Fixture kiểm trường hợp bằng hạn mức, quá hạn đúng ngưỡng, hóa đơn đã thanh toán đủ và khoản thu không nối được. Giới hạn thử 48 yêu cầu dựa trên hai trial trước kết thúc ở 40 khi còn gần 300 giây trong ngân sách mỗi task.

0.193.0 thu đủ hai trang nguồn cho hai khách trên mỗi biến thể. `s0100` mất 413,852 giây, tiếp tục mở lại nguồn và chưa lưu quyết định hoặc JSON. `s0113` mất 433,283 giây, lưu đúng một quyết định, còn thiếu hai quyết định và mục duyệt trong báo cáo. Có các lô bấm xác nhận rồi bấm Back bằng tọa độ thanh trình duyệt trong cùng yêu cầu, khiến agent trở lại trang cũ trước khi đọc trạng thái. 0.194.0 thử yêu cầu một lượt đối chiếu có cấu trúc ngay sau khi chụp nguồn, nhận PDF khi OCR tách riêng phần mở rộng và dừng lô sau nút xác nhận đã nhận diện để đọc ảnh sau thao tác. [Điểm 0.193.0](../../.harness-runs/local/k11-v193-evaluation/score.json) · [Trajectory s0100](../../.harness-runs/local/k11-v193-evaluation/jobs/public/d6.han-muc-cong-no.s0100__RcwoR7S/agent/trajectory.json) · [Trajectory s0113](../../.harness-runs/local/k11-v193-evaluation/jobs/public/d6.han-muc-cong-no.s0113__wrY4tYK/agent/trajectory.json)

`s0100` trên 0.194.0 lưu ba quyết định sau 352,027 giây. Một mã từ chối lưu sai và báo cáo không khớp. Ảnh hộp thoại cho thấy ô mã dưới nhãn có viền sáng và rộng 480 pixel. 0.195.0 thử dò ô bên dưới nhãn khi không có ô khớp cùng hàng, báo mã đã nhận diện từ OCR PDF và giữ cả phần tài liệu chụp sau khi cuộn. Khi OCR cho đủ số hàng và ghép được từng phân bổ đã ghi nhận với đúng hóa đơn, harness trả dữ liệu đã nối cho công cụ tính. Mọi trường hợp thiếu hàng hoặc thiếu căn cứ nối vẫn cần đối chiếu ảnh. [Trajectory s0100 trên 0.194.0](../../.harness-runs/local/k11-v194-evaluation/jobs/public/d6.han-muc-cong-no.s0100__bKXykJk/agent/trajectory.json) · [Ảnh hộp thoại](../../.harness-runs/local/k11-v194-evaluation/jobs/public/d6.han-muc-cong-no.s0100__bKXykJk/agent/desktop-028-01-01.png)

`s0113` trên 0.194.0 tính được số tiền bằng hạn mức sau khi kiểm lại. Một số lô bấm Duyệt rồi đi lùi, bỏ qua trang xác nhận. Bộ chấm ghi một quyết định đúng và thiếu hai quyết định. Pha agent mất 457,772 giây với hai timeout API. 0.195.0 nhận diện thao tác lưu theo nhãn Duyệt, Không duyệt và Từ chối để trả ảnh trước khi đi lùi trong cùng lô. Bản thử cũng có thể quay lại đơn ban đầu sau khi chụp bảng nguồn nếu đọc lại được cùng mã đơn và mã khách. [Điểm 0.194.0](../../.harness-runs/local/k11-v194-evaluation/score.json) · [Trajectory s0113](../../.harness-runs/local/k11-v194-evaluation/jobs/public/d6.han-muc-cong-no.s0113__wpup8qo/agent/trajectory.json)

Trên 0.195.0, `s0100` đã chụp tiếp PDF, ghép đúng hóa đơn với khoản thu đã phân bổ và quay lại đúng mã đơn. Agent vẫn ghi nhận nhầm một hóa đơn đã thanh toán là quá hạn, rồi lưu hai lần từ chối sai. Trial đạt 0 sau 273,672 giây và 34 yêu cầu. `s0113` lưu đúng lần duyệt bằng hạn mức đầu tiên, đi lùi về trang xác nhận và mất nhiều lượt quay lại hàng đợi. Trial đạt 0 sau 419,875 giây và 48 yêu cầu, với một quyết định sai và một quyết định thiếu. [Trajectory s0100](../../.harness-runs/local/k11-v195-evaluation/jobs/public/d6.han-muc-cong-no.s0100__9Mbkxts/agent/trajectory.json) · [Trajectory s0113](../../.harness-runs/local/k11-v195-evaluation/jobs/public/d6.han-muc-cong-no.s0113__MX4AG4z/agent/trajectory.json)

0.196.0 thử chuyển thẳng sang công cụ tính khi đủ hai bảng nguồn OCR và đối chiếu mã khách, giá trị, giờ đặt với ảnh hàng đợi. Một yêu cầu duyệt hay từ chối mâu thuẫn với số đã tính được trả về cho agent kiểm lại. Phát lại ảnh hàng đợi xác nhận đọc được sáu mã đơn và sáu giá trị nguồn ở hai biến thể. Một hàng có OCR thiếu dữ liệu khách và điều khoản, nên hai trường đó còn cần đối chiếu ảnh chi tiết. Lọc thêm các dải màu liên tục của thanh điều hướng để bộ nhận diện nút giữ được nút Duyệt thực. Sau khi kiểm lại trạng thái lưu, agent có thể quay về địa chỉ hàng đợi đã đọc từ thanh địa chỉ. Harness chỉ nhận địa chỉ của cùng dịch vụ, với địa chỉ OCR trùng qua hai lần đọc.

`s0100` trên 0.196.0 đã gọi công cụ tính với hóa đơn và phân bổ đúng, nhưng truyền 0 và 150.000.000 đồng cho hai hồ sơ hiển thị 150.000.000 và 200.000.000 đồng. Ba trạng thái lưu và JSON đều sai. Trial mất 372,439 giây và 48 yêu cầu. Ảnh PDF sau một lần cuộn dài chỉ có lề trắng. Agent tìm lại đoạn chứa mã bằng nhiều lượt điều hướng. 0.197.0 thử chụp các đoạn PDF có phần gối nhau, mặc định dùng hạn mức OCR đã đọc từ hồ sơ và yêu cầu trích đoạn quy chế trước khi dùng hạn mức khác. Khi mã khách bị tách trong bảng, bản thử bổ sung mã từ hàng có nhãn Khách hàng trên đúng chi tiết đơn. [Trajectory s0100 trên 0.196.0](../../.harness-runs/local/k11-v196-evaluation/jobs/public/d6.han-muc-cong-no.s0100__sMqSo9F/agent/trajectory.json)

`s0113` trên 0.196.0 lặp lại việc bấm Back ngay sau khi đã đọc thấy lần duyệt đầu lưu thành công. Sau 377,535 giây và 48 yêu cầu, ứng dụng có hai quyết định đúng và thiếu một lần duyệt. Địa chỉ hàng đợi trong ảnh còn có tham số tiếng Việt bị OCR cắt giữa giá trị. 0.197.0 giữ địa chỉ gốc nếu địa chỉ hàng đợi có tham số và dùng lại lối tắt nhìn thấy. Sau lần xác nhận có trạng thái cuối và cùng mã đơn, thao tác Back quay về hàng đợi để tránh mở lại trang xác nhận cũ. Phát lại ảnh và metadata của `s0113` xác nhận bộ nhận diện đọc được trạng thái cuối và mã khách ở chi tiết có mã bị mất trong bảng. [Điểm 0.196.0](../../.harness-runs/local/k11-v196-evaluation/score.json) · [Trajectory s0113](../../.harness-runs/local/k11-v196-evaluation/jobs/public/d6.han-muc-cong-no.s0113__fLYYf9k/agent/trajectory.json) · [Ảnh hàng đợi có tham số](../../.harness-runs/local/k11-v196-evaluation/jobs/public/d6.han-muc-cong-no.s0113__fLYYf9k/agent/desktop-initial-queue.png)

`s0100` trên 0.197.0 đọc đúng mã lý do từ ảnh giữa PDF và tính đúng cả ba đơn. Phản hồi tính đầu tiên bị cắt ở 4.096 token. Sau khi quay lại hồ sơ nhiều lần, cùng model V Flash trả được phép tính trong giới hạn. Trial lưu đúng lần duyệt bằng hạn mức và hết 48 yêu cầu sau 390,170 giây khi còn thiếu hai quyết định. 0.198.0 thử giữ lượt gọi công cụ tính thêm một yêu cầu khi phản hồi chưa hoàn chỉnh, tự điền các dòng OCR đã khớp và lưu bằng chứng trạng thái cuối khi hộp thoại đóng ngay trên chi tiết. Fixture mô phỏng phản hồi bị cắt và kiểm cả hai yêu cầu dùng cùng khách. [Trajectory s0100 trên 0.197.0](../../.harness-runs/local/k11-v197-evaluation/jobs/public/d6.han-muc-cong-no.s0100__Ntd5FYn/agent/trajectory.json)

`s0113` đạt 1 điểm trên 0.197.0 sau 214,919 giây, 28 yêu cầu và 430.432 token. Công cụ tính dùng mức 250.000.000 đồng đọc từ hồ sơ. Ở đơn sau, harness bổ sung mã khách từ chi tiết rồi đưa cả hai đơn của cùng khách vào phép đối chiếu theo giờ đặt. Cả ba quyết định và JSON khớp bộ chấm. 0.198.0 chạy lại biến thể này vì lệnh gọi công cụ tính và cách ghi nhận trạng thái sau lưu đã thay đổi. [Điểm 0.197.0](../../.harness-runs/local/k11-v197-evaluation/score.json) · [Trajectory s0113](../../.harness-runs/local/k11-v197-evaluation/jobs/public/d6.han-muc-cong-no.s0113__6RUdX4K/agent/trajectory.json)

`s0100` trên 0.198.0 mất 385,578 giây và 48 yêu cầu. JSON khớp ground truth, hai quyết định đã lưu đúng và lần duyệt còn lại chưa lưu. V Flash và V Pro đều có lượt truyền bản sao bảng nguồn dưới dạng chuỗi JSON. Sau khi gửi lại bằng mảng, V Flash tính đúng. Sau lần duyệt đầu, harness xác minh trạng thái và quay thẳng về hàng đợi. Ở hộp thoại từ chối, agent từng điền mã vào ô ghi chú rồi mới sửa đúng. 0.199.0 ưu tiên các dòng đã đọc và ghép đủ từ OCR, đọc mảng JSON khi nguồn cần nhập tay, thử lại một lần nếu kết quả tính chưa hợp lệ, và chỉ ra nút lưu cùng ô mã lý do theo điều khiển trong ảnh. Lần từ chối có ký hiệu ở trước trạng thái cũng được ghi nhận khi đọc lại. [Trajectory s0100 trên 0.198.0](../../.harness-runs/local/k11-v198-evaluation/jobs/public/d6.han-muc-cong-no.s0100__EHy7AJF/agent/trajectory.json)

`s0113` trên 0.198.0 cũng ghi JSON đúng, lưu đúng hai quyết định và thiếu một lần duyệt. Trial mất 370,182 giây với 48 yêu cầu. 0.199.0 đưa trạng thái đọc lại vào danh sách ban đầu theo từng mã đơn để agent phân biệt việc đã lưu với dự định trong JSON. Harness nhắc kiểm lại phần thiếu nếu model dừng sớm và còn lượt. [Điểm 0.198.0](../../.harness-runs/local/k11-v198-evaluation/score.json) · [Trajectory s0113](../../.harness-runs/local/k11-v198-evaluation/jobs/public/d6.han-muc-cong-no.s0113__en3ddfs/agent/trajectory.json)

### Kiểm tra hồi quy K11

`d6.duyet-nghi-phep.s0100` giữ **1 điểm** trên snapshot cuối `09bf8a32`, `-n 1`, `max_turns=40`, `desktop_trace_frames=true` và điều phối mặc định như lượt K10 đạt 1 trước đây. Ca đại diện đi qua OCR điều khiển, dò vùng nút Lưu, thao tác biểu mẫu và đọc lại trên desktop. Trajectory xác nhận cả hai lần lưu bấm đúng nút trong ảnh, cùng tâm nút `(79, 535)` với lượt K10 trước. Bộ chấm xác nhận JSON, thay đổi quỹ phép, quyết định, nhật ký nghiệp vụ và nhật ký desktop. Trial cuối có 205,040 giây pha agent, 23 yêu cầu, 326.166 token, 0,012 giây chờ quota và 0 lỗi 429, timeout API hoặc retry gateway. [Điểm hồi quy](../../.harness-runs/local/k11-v199-k10-regression/score.json) · [Trajectory hồi quy](../../.harness-runs/local/k11-v199-k10-regression/jobs/public/d6.duyet-nghi-phep.s0100__VFBJcda/agent/trajectory.json) · [Mốc K10](../../.harness-runs/local/k10-v188-final/score.json)

Workspace cuối qua 362 kiểm thử harness và 51 kiểm thử bộ chấm host. Fixture tái hiện nét gạch chân xanh ngọc, điều khiển biểu mẫu, vùng bên dưới nhãn, hộp thoại lưu, điều hướng và phép tính công nợ. Wheel offline chứa đủ 18 tệp Python, khớp từng byte với snapshot. `git diff --check` qua. [Kiểm thử harness](../../.harness-runs/local/k11-v199-final-unit-tests.log) · [Kiểm thử host](../../.harness-runs/local/k11-v199-final-host-tests.log)

Phạm vi Harbor ngoài Goal là một ca hồi quy đại diện. Các giao diện và biến thể khác dùng chung phần nhận diện nút hoặc liên kết được kiểm bằng fixture trong phạm vi thay đổi. Chưa xác nhận `-n 2` vì job baseline đã hết dải subnet Docker, nên toàn bộ kết quả có điểm trong Goal dùng `-n 1`.

### Tái lập baseline K11

Chạy từ gốc repo trong Bash với môi trường Python của Track 2. Dùng tên mới để giữ các job đã thu.

```bash
runs=.harness-runs/local
tasks=(--task d6.han-muc-cong-no.s0100 --task d6.han-muc-cong-no.s0113)
baseline="$runs/k11-v188-baseline/agent-src/personal_harness"
options=(--ak max_turns=40 --ak desktop_trace_frames=true)
python local_eval/track2 local score --job ground-truth/public/job "${tasks[@]}" --name k11-reproduce-reference
python local_eval/track2 local run -n 2 "${options[@]}" --agent-source "$baseline" \
  "${tasks[@]}" --name k11-reproduce-baseline
# Nếu lỗi cấp subnet như job đầu, chạy lại các trial thiếu điểm với cùng mã và tùy chọn.
python local_eval/track2 local run -n 1 "${options[@]}" --agent-source "$baseline" \
  "${tasks[@]}" --name k11-reproduce-baseline-retry
python local_eval/track2 local score --latest-completed "${tasks[@]}" \
  --job "$runs/k11-reproduce-baseline/jobs/public" \
  --job "$runs/k11-reproduce-baseline-retry/jobs/public" --name k11-reproduce-baseline-combined
```

### Tái lập điểm cuối và hồi quy K11

```bash
runs=.harness-runs/local
tasks=(--task d6.han-muc-cong-no.s0100 --task d6.han-muc-cong-no.s0113)
snapshot="$runs/k11-v199-evaluation/agent-src/personal_harness"
python local_eval/track2 local run -n 1 --ak max_turns=48 --ak desktop_trace_frames=true \
  --agent-source "$snapshot" "${tasks[@]}" --name k11-reproduce-final
python local_eval/track2 local run -n 1 --ak max_turns=40 --ak desktop_trace_frames=true \
  --agent-source "$snapshot" --task d6.duyet-nghi-phep.s0100 --name k11-reproduce-k10-regression
PYTHONPATH=src python -m unittest discover -s tests -q
PYTHONPATH=src python -m unittest discover -s local_eval -q
git diff --check
```

`src/personal_harness/` trong workspace khớp từng byte với snapshot cuối. Các tệp mã nguồn thay đổi so với baseline gồm `container_reader.py`, `credit_ledger.py`, `desktop_progress.py`, `minimal_harness.py` và `remote_desktop.py`. Các kiểm thử K11 nằm trong `tests/test_approval_workflows.py`, `tests/test_credit_ledger.py` và `local_eval/test_desktop.py`. `PUBLIC_TASKS.md` cập nhật trạng thái nhóm.

## 2026-12-28 · K10 · Duyệt nghỉ phép qua desktop ảo

K10 tăng từ **1/2 (50%)** lên **2/2 (100%)** trên harness **0.188.0**. Hai lượt cuối dùng cùng snapshot `bfd85be805afc69a3ea4bb9315d068517f50caa1973b1e9aef8bf9622887d444`, cấu hình model mặc định của gateway, `max_turns=40`, `desktop_trace_frames=true` và `-n 1`. Bộ chấm xác nhận trạng thái, quỹ phép, nhật ký nghiệp vụ, JSON và nhật ký desktop của cả hai task. [Điểm cuối](../../.harness-runs/local/k10-v188-final/score.json)

| Task | Baseline 0.181.0 | Cuối 0.188.0 | Pha agent cuối (giây) | Yêu cầu cuối | Token vào và ra cuối |
| --- | ---: | ---: | ---: | ---: | ---: |
| [`d6.duyet-nghi-phep.s0100`](../../.harness-runs/local/k10-v188-confirm/jobs/public/d6.duyet-nghi-phep.s0100__NE3aBXj/agent/trajectory.json) | 1 | 1 | 107,906 | 12 | 159.616 |
| [`d6.duyet-nghi-phep.s0102`](../../.harness-runs/local/k10-v188-focused/jobs/public/d6.duyet-nghi-phep.s0102__Afwsjn4/agent/trajectory.json) | 0 | 1 | 243,143 | 40 | 520.038 |

Hai trial cuối dùng 52 yêu cầu và 679.654 token. V Swift dùng 24 yêu cầu với 299.237 token, V Flash dùng 22 với 297.716 token và V Pro dùng 6 với 82.701 token. Tổng pha agent là 351,049 giây, gồm 9,804 giây chờ quota. Có 0 lỗi 429, 0 timeout API và 0 retry gateway. Job `focused` và `confirm` lần lượt mất 271,254 và 132,353 giây tính cả các pha Harbor. Lượt đầu `-n 2` gặp lỗi cấp subnet Docker. Điểm cuối xác nhận ở `-n 1`. Các đối chứng pin model dùng 0.184.0 để giữ điều kiện thu thập giống nhau. Vì cả ba đạt 0, bản cuối 0.188.0 giữ điều phối mặc định và xác nhận lại cả hai task. Chưa đo riêng ba model hay chạy `-n 2` trên 0.188.0.

Baseline 0.181.0 đạt **1/2 (50%)**. Job đầu chọn hai task K10 với `-n 2` nhưng Docker hết dải subnet khi dựng môi trường. Cả hai trial được chạy lại trong một job `-n 1`, giữ snapshot `e33b3bc91f4756922048ebd76c23399d8c1d86d5309c3c711020cb960ae7bec6`, `max_turns=32`, `desktop_trace_frames=true` và cấu hình model mặc định của gateway. Dùng `--latest-completed` để giữ lịch sử lỗi dựng và chọn trial hoàn tất. [Điểm baseline](../../.harness-runs/local/k10-v181-baseline-combined/score.json) · [Job `-n 2`](../../.harness-runs/local/k10-v181-baseline/score.json)

| Task | Baseline | Pha agent (giây) | Yêu cầu | Token vào và ra |
| --- | ---: | ---: | ---: | ---: |
| [`d6.duyet-nghi-phep.s0100`](../../.harness-runs/local/k10-v181-baseline-retry/jobs/public/d6.duyet-nghi-phep.s0100__yKhRmFE/agent/trajectory.json) | 1 | 249,003 | 32 | 450.349 |
| [`d6.duyet-nghi-phep.s0102`](../../.harness-runs/local/k10-v181-baseline-retry/jobs/public/d6.duyet-nghi-phep.s0102__QKRFBRU/agent/trajectory.json) | 0 | 213,422 | 32 | 425.908 |

Hai trial baseline dùng 29 yêu cầu V Swift (376.185 token), 29 V Flash (418.159 token) và 6 V Pro (81.913 token). Tổng thời gian chờ quota là 11,673 giây. Hai trial ghi 0 lỗi 429 và 0 timeout API. `s0100` lưu và báo cáo đủ hai quyết định dù mất lượt dò menu. `s0102` lưu quyết định từ chối và đi lùi từ trang sau lưu về trang xác nhận. Sau nhiều lần mở lại chi tiết và xác nhận, trial hết 32 yêu cầu khi còn thiếu quyết định duyệt, biến động quỹ phép và mục được duyệt trong JSON. [Ảnh sau lần lưu từ chối](../../.harness-runs/local/k10-v181-baseline-retry/jobs/public/d6.duyet-nghi-phep.s0102__QKRFBRU/agent/desktop-020-01-01.png)

Bộ chấm nhóm `desktop` yêu cầu khớp toàn bộ diff ứng dụng, JSON và nhật ký desktop hoàn chỉnh. Tự chấm ground truth đạt 2/2. Fixture kiểm mã lý do sai, biến động quỹ phép sai, bản ghi ngoài phạm vi, JSON tương đương, báo cáo thiếu và nhật ký bị cắt. Rubric `8cb692f9ac1ebd01e4bb8bcc6daac86c6fbd83c3bdb6447ee0d8055ad57120df`, quy tắc desktop `a0fe459fb402c4ecccf217db8815d70e645e34d1525a20c0591b0f0a83c6f514` và manifest ground truth `69a0ad33dc15c41d64bec0cea94f45cfd93f3313d2d837a0946c6be7edb05a68` giữ nguyên. [Tự kiểm ground truth](../../.harness-runs/local/k10-reference-check/score.json)

0.182.0 thêm `open_detail` cho trang có hồ sơ ở đầu, lịch hoặc biểu mẫu ở cuối. Công cụ bấm liên kết theo tọa độ đã thấy, đợi OCR xác nhận mã ở tiêu đề, chụp phần đầu rồi cuộn xuống và chụp phần cuối. Nếu mã không khớp, công cụ dừng trước khi cuộn và trả ảnh hiện tại. Agent có thể dùng lại ảnh đầu khi điền quyết định ở cuối trang. Prompt nhắc lưu và đọc lại từng mục độc lập, rồi về danh sách qua liên kết đang thấy để xử lý mã tiếp theo. Công cụ cũng nhận các dạng tham số tương đương đã xuất hiện trong trajectory.

Lượt đầu 0.182.0 nâng `s0102` từ 0 lên 1 với 32 yêu cầu và 217,326 giây pha agent. Agent truyền vùng tìm lấy từ danh sách vào `open_detail`. Công cụ mở đúng đơn, dừng khi không đọc được mã ở vùng chỉ định rồi trả ảnh cho agent tiếp tục. Agent lưu cả hai quyết định qua form xác nhận và ghi JSON ở yêu cầu cuối. 0.183.0 sửa điều kiện xác nhận để một liên kết danh sách tìm thấy từ thao tác trước trong cùng lô không thể thay chứng cứ định danh trang chi tiết. Fixture kiểm trực tiếp tình huống hai thao tác xen nhau. [Điểm 0.182.0 trên s0102](../../.harness-runs/local/k10-v182-focused/score.json) · [Trajectory](../../.harness-runs/local/k10-v182-focused/jobs/public/d6.duyet-nghi-phep.s0102__iozPrrA/agent/trajectory.json)

`s0100` trên 0.183.0 đã lưu đúng lần từ chối và tạo JSON đúng. Lượt duyệt bị chặn trước khi thực thi vì lô có `fill` với giá trị rỗng để xóa mã lý do. 0.184.0 hỗ trợ xóa nội dung bằng thao tác bàn phím và giữ yêu cầu mã không rỗng khi mở liên kết. Công cụ cũng ghép hai mảnh có gạch chân của một mã bị xuống dòng ngay sau dấu gạch nối, khi cả hai mảnh chỉ có một cách ghép. Tọa độ mảnh dưới dùng để bấm và trung điểm hai mảnh dùng để gắn mã vào đúng hàng của bảng. Fixture kiểm cả trường hợp có và thiếu gạch chân. [Trajectory s0100 trên 0.183.0](../../.harness-runs/local/k10-v183-final/jobs/public/d6.duyet-nghi-phep.s0100__vznak66/agent/trajectory.json)

Trên 0.184.0 với model mặc định, `s0100` mở được liên kết theo mã đầy đủ khi ảnh chụp thể hiện mã trên hai dòng. Agent vẫn lặp giữa danh sách và chi tiết, chưa lưu đúng đơn được duyệt và ghi sai JSON. Diff chỉ có lần từ chối đúng. `s0102` đạt 1 với 21 yêu cầu và 153,299 giây pha agent. Các lần đổi model trong lượt mặc định đi cùng thay đổi cách thao tác, nên đối chứng Flash, Swift và Pro được đặt trên cùng snapshot, giới hạn 32 yêu cầu và chạy tuần tự. [Điểm 0.184.0 mặc định](../../.harness-runs/local/k10-v184-final/score.json) · [Trajectory s0100](../../.harness-runs/local/k10-v184-final/jobs/public/d6.duyet-nghi-phep.s0100__Emzc7t8/agent/trajectory.json)

### Đối chứng model trên `s0100`

Các job dùng snapshot 0.184.0 `9419f595b15785dd3c9e9878a9d01a4bba65768a7d858e38394e674386797037` và cùng tùy chọn, mỗi job pin một model qua gateway. Token là tổng đầu vào và đầu ra.

| Model | Điểm | Pha agent (giây) | Yêu cầu | Token | Chờ quota (giây) | 429 | Timeout |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [V Pro](../../.harness-runs/local/k10-v184-matrix-v-pro/score.json) | 0 | 516,281 | 32 | 334.695 | 273,205 | 0 | 0 |
| [V Swift](../../.harness-runs/local/k10-v184-matrix-v-swift/score.json) | 0 | 296,649 | 19 | 245.577 | 89,200 | 0 | 0 |
| [V Flash](../../.harness-runs/local/k10-v184-matrix-v-flash/score.json) | 0 | 313,737 | 25 | 330.822 | 117,551 | 0 | 0 |

V Pro dùng hết lượt khi còn đang đọc quy chế và dò cách mở chi tiết nên chưa lưu quyết định. V Swift ghi được cả hai quyết định và báo cáo, nhưng từ chối nhầm đơn có số ngày xin nghỉ bằng số ngày phép còn lại. V Flash lưu đúng toàn bộ thay đổi trong ứng dụng, song gán nhầm quyết định theo mã trong JSON và thêm một đơn ngoài phạm vi. Ba lượt ghi 0 retry gateway. Kết quả chưa đủ căn cứ đổi routing. [Trajectory V Pro](../../.harness-runs/local/k10-v184-matrix-v-pro/jobs/public/d6.duyet-nghi-phep.s0100__iNeSguX/agent/trajectory.json) · [Trajectory V Swift](../../.harness-runs/local/k10-v184-matrix-v-swift/jobs/public/d6.duyet-nghi-phep.s0100__BPnBEBg/agent/trajectory.json) · [Trajectory V Flash](../../.harness-runs/local/k10-v184-matrix-v-flash/jobs/public/d6.duyet-nghi-phep.s0100__VtRk8Fk/agent/trajectory.json)

0.185.0 mở rộng cách đọc chi tiết cho mã xuống dòng thuộc hàng khớp phạm vi trong đề. Khi ảnh toàn màn hình cho thấy duy nhất một liên kết như vậy, lệnh mở đơn lẻ tra lại liên kết theo mã trên ảnh hiện tại, xác nhận tiêu đề trang mới, chụp đầu trang rồi cuộn xuống. Các thao tác trong lô, các vùng crop và liên kết trùng mã tiếp tục dùng hành vi cũ. Prompt nhắc đọc đúng phép so sánh khi dữ kiện bằng hạn mức. Kiểm thử kiểm cả hai phần mã hợp lệ, khoảng trống giữa hai dòng, hàng sai phạm vi và nhãn trùng. Phát lại metadata ảnh của lượt mặc định 0.184.0 cho thấy chín lượt `click_link` đủ điều kiện trên `s0100` và không có trên `s0102`.

Lượt 0.185.0 mở đúng đơn, trả ảnh đầu và cuối trang, rồi tính đúng quyết định từ chối. Agent gọi Lưu và Back cùng lô. Diff xác nhận lần từ chối đã lưu, nhưng agent nhìn lại biểu mẫu cũ và lặp thao tác, sau đó hết 32 yêu cầu trong 237,920 giây. 0.186.0 dừng lô sau thao tác lưu hoặc xác nhận nhận diện được khi phía sau có lệnh lịch sử trình duyệt. Công cụ trả ảnh mới để agent đọc kết quả. Bộ nhận diện nút có thể khớp nhãn cơ sở với bộ đếm trong ngoặc khi tìm thấy đúng một nút. Các ca kiểm thử xác nhận nhãn trùng vẫn trả nhiều vị trí và Back không được gửi sau Lưu trong cùng lô. Giới hạn lượt của lần xác nhận được tăng từ 32 lên 40 vì trial trước hết lượt khi còn hơn 360 giây trong ngân sách 600 giây. [Điểm 0.185.0](../../.harness-runs/local/k10-v185-focused/score.json) · [Trajectory](../../.harness-runs/local/k10-v185-focused/jobs/public/d6.duyet-nghi-phep.s0100__tuDWXM2/agent/trajectory.json)

Trên 0.186.0, `s0100` dùng `open_detail` cho cả hai mã và đọc lại thông báo sau khi lưu quyết định đầu. Sau khi đối chiếu lại quy chế, agent chọn duyệt cho đơn còn lại và ghi đúng JSON trong lượt cuối. Bộ chấm xác nhận đủ diff, JSON và nhật ký desktop. Lượt này vẫn có thao tác lặp sau thông báo lỗi lưu và dùng đủ 40 yêu cầu. [Điểm s0100](../../.harness-runs/local/k10-v186-focused/score.json) · [Trajectory](../../.harness-runs/local/k10-v186-focused/jobs/public/d6.duyet-nghi-phep.s0100__7RQQwUf/agent/trajectory.json)

Lần xác nhận `s0102` trên 0.186.0 khớp toàn bộ diff ứng dụng và nhật ký desktop. Agent đã thấy từng trang xác nhận, sau đó ảnh chi tiết hiện đơn đã được xử lý. Khi quay lại danh sách, agent mất dấu đơn đã duyệt và tạo JSON rỗng. Điểm gộp 0.186.0 ở vòng này là 1/2. 0.187.0 thử ghép số OCR theo cột của bảng số dư và đưa cả giá trị gốc lẫn phép trừ ra kết quả công cụ. Dữ liệu ảnh 0.186.0 phát lại cho thấy hai đơn `s0100` đều có cột được hưởng 14 và đã dùng 10, trong khi agent có lúc đọc nhầm cột đã dùng thành 14. [Điểm gộp 0.186.0](../../.harness-runs/local/k10-v186-final/score.json) · [Trajectory s0102](../../.harness-runs/local/k10-v186-confirm/jobs/public/d6.duyet-nghi-phep.s0102__pUXbdDv/agent/trajectory.json)

Vòng thử 0.187.0 trả đúng các giá trị của hai cột cho `s0100`. JSON cuối khớp, nhưng agent đã lưu sai một quyết định trước khi đối chiếu lại. Diff thiếu lần duyệt và biến động quỹ phép. Lượt này dừng ở 40 yêu cầu sau 392,045 giây, đạt 0, nên không chạy `s0102` trên bản thử này. Lượt 0.186.0 trên `s0102` đã lưu đúng trạng thái và chỉ sai báo cáo. Chạy lại riêng `s0102` với nguyên snapshot và điều kiện để kiểm tra mức lặp lại, giữ cả hai lượt đã chấm. [Điểm 0.187.0](../../.harness-runs/local/k10-v187-focused/score.json) · [Trajectory](../../.harness-runs/local/k10-v187-focused/jobs/public/d6.duyet-nghi-phep.s0100__239vgSy/agent/trajectory.json)

Lần chạy lại `s0102` trên 0.186.0 tiếp tục khớp diff và ghi sai JSON. Trajectory cho thấy agent dùng số dư sau khi duyệt để tính lại quyết định của chính đơn đó. Bản thử 0.188.0 giữ ảnh xem trước có mã và ảnh chi tiết sau xác nhận khi OCR thấy lại cùng mã cùng dòng trạng thái. Kết quả đọc lại tồn tại qua các lượt đổi trang và đổi model. Prompt yêu cầu cập nhật báo cáo ngay sau khi đọc lại từng lần lưu và giữ số dư trước thao tác làm căn cứ quyết định. Fixture kiểm việc ghi nhận đúng mã, đúng nút và đúng trang sau xác nhận. Phát lại metadata `s0102` từ lượt đầu 0.186.0 nhận được hai lần đọc lại trạng thái sau xác nhận. [Điểm gộp sau lượt chạy lại](../../.harness-runs/local/k10-v186-final-retry/score.json) · [Trajectory s0102](../../.harness-runs/local/k10-v186-retry/jobs/public/d6.duyet-nghi-phep.s0102__3XFSdQG/agent/trajectory.json)

Trên 0.188.0, `s0102` ghi nhận hai lần đọc lại theo mã ở bước 24 và 37, sau đó tạo JSON đúng ở yêu cầu cuối. Diff ứng dụng và nhật ký desktop cũng khớp. Pha agent mất 243,143 giây và dùng 40 yêu cầu. [Điểm s0102](../../.harness-runs/local/k10-v188-focused/score.json) · [Trajectory](../../.harness-runs/local/k10-v188-focused/jobs/public/d6.duyet-nghi-phep.s0102__Afwsjn4/agent/trajectory.json)

`s0100` trên 0.188.0 mở đúng hai chi tiết theo mã xuống dòng, chọn mục trạng thái theo nhãn trong menu và dùng nhãn Lưu cho cả hai nút có bộ đếm. Giao diện trả thông báo đã lưu sau mỗi quyết định. Agent tạo JSON rồi đọc lại danh sách. [Điểm s0100](../../.harness-runs/local/k10-v188-confirm/score.json) · [Trajectory](../../.harness-runs/local/k10-v188-confirm/jobs/public/d6.duyet-nghi-phep.s0100__NE3aBXj/agent/trajectory.json)

344 kiểm thử harness và 50 kiểm thử bộ chấm host đạt trên worktree 0.188.0. Wheel dựng offline có 17 mô-đun khớp từng byte với snapshot Harbor. Chấm độc lập lại hai job cuối cho cùng điểm và cùng tập kiểm tra. Các tệp đổi trong K10 gồm `src/personal_harness/container_reader.py`, `src/personal_harness/desktop_progress.py`, `src/personal_harness/minimal_harness.py`, `src/personal_harness/remote_desktop.py`, `tests/test_approval_workflows.py`, `tests/test_desktop_progress.py`, `local_eval/test_desktop.py`, `PUBLIC_TASKS.md` và `EXPERIMENT.md`. [Báo cáo chấm lại](../../.harness-runs/local/k10-v188-audit-rescore/score.json)

Ca hồi quy `d1.duyet-phieu-chi-gui.s0116` từng đạt 1 trên 0.181.0 với V Pro. Ca này đi qua bộ mở liên kết, lựa chọn trạng thái và nút lưu dùng chung. Lượt đầu trên 0.188.0 lưu đúng quyết định đầu nhưng dừng ở `gateway_budget`, nên thiếu quyết định thứ hai và JSON. Agent truyền vùng của danh sách cho `open_detail`, công cụ không thấy mã trong vùng này và trả ảnh chi tiết để tiếp tục. Lượt đầu dùng 27 yêu cầu, 349.295 token, 526,152 giây pha agent và 357,176 giây chờ quota, với 1 lỗi 429, 1 retry và 0 timeout API. Chạy lại cùng ca và cùng tùy chọn sau lỗi quota. [Điểm lượt đầu](../../.harness-runs/local/k10-v188-k01-regression/score.json)

Lượt V Pro thứ hai đạt 0. Container ghi `apt-get update` quá 20 giây khi chuẩn bị OCR. Trajectory có 14 khung ảnh desktop trả về và không khung nào có nhãn OCR. Agent dùng hết 32 yêu cầu sau 519,770 giây, gồm 351,953 giây chờ quota, với 358.605 token và 0 lỗi 429. Bộ chấm ghi hai quyết định chưa lưu và JSON sai hai trường. Giữ hai lượt pin V Pro trong báo cáo gộp của ca hồi quy và chạy cùng ca với cấu hình gateway của bản cuối K10. [Lượt thứ hai](../../.harness-runs/local/k10-v188-k01-regression-retry/score.json) · [Hai lượt V Pro](../../.harness-runs/local/k10-v188-k01-regression-combined/score.json)

Lượt dùng cấu hình gateway trên 0.188.0 chấm 0 sau 295,813 giây, 30 yêu cầu, 417.740 token, 0 lỗi 429 và 0 timeout. Agent lưu đúng phiếu đầu bằng `choose_option`, `fill` và nút Lưu có bộ đếm. Ở phiếu tiếp theo, agent gửi tọa độ của ảnh trước khi cuộn tới form mới. Công cụ dừng lô vì không tìm được mục chọn. JSON sau cùng đúng, còn thiếu lượt duyệt và nhật ký nghiệp vụ tương ứng. Chạy cùng ca trên snapshot 0.181.0 để đối chiếu với cùng cấu hình gateway, `max_turns=40` và `desktop_trace_frames=true`. [Điểm hồi quy gateway](../../.harness-runs/local/k10-v188-k01-regression-gateway/score.json) · [Trajectory](../../.harness-runs/local/k10-v188-k01-regression-gateway/jobs/public/d1.duyet-phieu-chi-gui.s0116__5xaN78Y/agent/trajectory.json)

Đối chiếu 0.181.0 theo cấu hình gateway đạt 0 sau 282,932 giây, 40 yêu cầu, 439.641 token, 0 lỗi 429 và 0 timeout API. Container 0.181.0 cũng ghi `apt-get update` quá 20 giây khi chuẩn bị OCR, rồi không lưu quyết định. Lượt này xác nhận lỗi chuẩn bị OCR có thể xảy ra trên cả hai snapshot. Điều kiện OCR khác nhau nên hai lượt gateway chưa tách được ảnh hưởng của thay đổi harness lên điểm K01. [Điểm đối chiếu 0.181.0](../../.harness-runs/local/k10-v181-k01-regression-gateway/score.json) · [Trajectory](../../.harness-runs/local/k10-v181-k01-regression-gateway/jobs/public/d1.duyet-phieu-chi-gui.s0116__5b34LKU/agent/trajectory.json)

0.190.0 thử mở chi tiết tự động cho cả liên kết mã nằm trên một dòng nếu OCR gắn mã vào hàng khớp phạm vi và lệnh tiếp theo chỉ chờ. Phát lại metadata của K01 trên 0.188.0 xác định sáu lượt mở đủ điều kiện. 72 kiểm thử tập trung đạt, gồm trường hợp chờ sau khi mở, thao tác form trong cùng lô và mã ngoài phạm vi. Ca K01 trên 0.190.0 tiếp tục gặp timeout ở bước chuẩn bị OCR. Trial đạt 0 sau 318,568 giây, 40 yêu cầu, 529.598 token, 0 lỗi 429 và 0 timeout API. K10 chốt trên 0.188.0. Khả năng ca K01 đạt lại 1 trên snapshot cuối còn chưa được xác nhận. [Điểm bản thử 0.190.0](../../.harness-runs/local/k10-v190-k01-regression/score.json) · [Trajectory](../../.harness-runs/local/k10-v190-k01-regression/jobs/public/d1.duyet-phieu-chi-gui.s0116__5Bd6yXf/agent/trajectory.json)

### Tái lập K10

Chạy từ gốc repo trong Bash với môi trường đã cài Harbor. Tên bên dưới dành cho lượt tái lập mới. Giữ job cũ để có lịch sử thử nghiệm.

```bash
runs=.harness-runs/local
tasks=(--task d6.duyet-nghi-phep.s0100 --task d6.duyet-nghi-phep.s0102)
options=(--ak max_turns=32 --ak desktop_trace_frames=true)
baseline="$runs/k10-v181-baseline/agent-src/personal_harness"
comparison="$runs/k10-v184-final/agent-src/personal_harness"

python local_eval/track2 local score --job ground-truth/public/job \
  "${tasks[@]}" --name k10-reproduce-reference
python local_eval/track2 local run -n 2 "${options[@]}" --agent-source "$baseline" \
  "${tasks[@]}" --name k10-reproduce-baseline
# Nếu cả hai trial thiếu điểm do lỗi cấp subnet, chạy lại hai task ở -n 1.
python local_eval/track2 local run -n 1 "${options[@]}" --agent-source "$baseline" \
  "${tasks[@]}" --name k10-reproduce-baseline-retry
python local_eval/track2 local score --latest-completed "${tasks[@]}" \
  --job "$runs/k10-reproduce-baseline/jobs/public" \
  --job "$runs/k10-reproduce-baseline-retry/jobs/public" --name k10-reproduce-baseline-combined

for model in v-pro v-swift v-flash; do
  python local_eval/track2 local run -n 1 "${options[@]}" --agent-source "$comparison" \
    --model "$model" --task d6.duyet-nghi-phep.s0100 --name "k10-reproduce-matrix-$model"
done

PYTHONPATH=src python -m unittest discover -s tests -q
python -m unittest discover -s local_eval -q
```

Lệnh đối chiếu lại hai lượt 0.186.0 đã hoàn tất dùng nguyên cấu hình Harbor từ các job và kiểm tra khớp mã nguồn trước khi gộp.

```bash
python local_eval/track2 local score --latest-completed "${tasks[@]}" \
  --job "$runs/k10-v186-focused/jobs/public" --job "$runs/k10-v186-confirm/jobs/public" \
  --name k10-reproduce-v186-merged
```

Hai lượt cuối và ca hồi quy dùng cùng snapshot mã. Lệnh hồi quy giữ model và tùy chọn đã dùng khi K01 `s0116` đạt điểm.

```bash
final_source="$runs/k10-v188-focused/agent-src/personal_harness"
final_options=(--ak max_turns=40 --ak desktop_trace_frames=true)
python local_eval/track2 local run -n 1 "${final_options[@]}" --agent-source "$final_source" \
  --task d6.duyet-nghi-phep.s0102 --name k10-reproduce-v188-focused
python local_eval/track2 local run -n 1 "${final_options[@]}" --agent-source "$final_source" \
  --task d6.duyet-nghi-phep.s0100 --name k10-reproduce-v188-confirm
python local_eval/track2 local score --latest-completed "${tasks[@]}" \
  --job "$runs/k10-reproduce-v188-focused/jobs/public" \
  --job "$runs/k10-reproduce-v188-confirm/jobs/public" --name k10-reproduce-v188-final
python local_eval/track2 local run -n 1 "${options[@]}" --agent-source "$final_source" \
  --model v-pro --task d1.duyet-phieu-chi-gui.s0116 --name k10-reproduce-v188-k01-regression
python local_eval/track2 local run -n 1 "${options[@]}" --agent-source "$final_source" \
  --model v-pro --task d1.duyet-phieu-chi-gui.s0116 --name k10-reproduce-v188-k01-retry
python local_eval/track2 local score --latest-completed --task d1.duyet-phieu-chi-gui.s0116 \
  --job "$runs/k10-reproduce-v188-k01-regression/jobs/public" \
  --job "$runs/k10-reproduce-v188-k01-retry/jobs/public" --name k10-reproduce-v188-k01-combined
python local_eval/track2 local run -n 1 "${final_options[@]}" --agent-source "$final_source" \
  --task d1.duyet-phieu-chi-gui.s0116 --name k10-reproduce-v188-k01-gateway
python local_eval/track2 local run -n 1 "${final_options[@]}" --agent-source "$baseline" \
  --task d1.duyet-phieu-chi-gui.s0116 --name k10-reproduce-v181-k01-gateway
candidate_source="$runs/k10-v190-k01-regression/agent-src/personal_harness"
python local_eval/track2 local run -n 1 "${final_options[@]}" --agent-source "$candidate_source" \
  --task d1.duyet-phieu-chi-gui.s0116 --name k10-reproduce-v190-k01-regression
```

## 2026-12-28 · K01 · Duyệt phiếu chi qua desktop ảo

K01 tăng từ **0/3 (0%)** lên **3/3 (100%)** trên harness **0.181.0** với V Pro. Bộ chấm xác nhận cả sáu quyết định đã lưu đúng, toàn bộ diff trong phạm vi, ba báo cáo JSON và ba nhật ký desktop đầy đủ. Báo cáo gộp chọn các trial hoàn tất mới nhất và giữ hai lần thử trước đạt 0 trên cùng cấu hình. [Điểm cuối](../../.harness-runs/local/k01-v181-final-retry/score.json)

Baseline 0.177.0 (`f3954f1`) đạt **0/3**. Job đầu chọn cả ba biến thể với `-n 2`. Docker báo `all predefined address pools have been fully subnetted` khi dựng `s0104` và `s0105`. Hai biến thể được chạy lại ở `-n 1` bằng cùng snapshot và tùy chọn. Báo cáo gộp giữ cả hai lần dựng lỗi và chọn các trial hoàn tất qua `--latest-completed`. [Baseline gộp](../../.harness-runs/local/k01-baseline-combined/score.json) · [Job đầu](../../.harness-runs/local/k01-baseline-f3954f1/score.json) · [Job chạy lại](../../.harness-runs/local/k01-baseline-f3954f1-retry/score.json)

| Task | Baseline | Cuối | Pha agent baseline → cuối (giây) | Yêu cầu baseline → cuối | Token vào và ra baseline → cuối | Trajectory |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `d1.duyet-phieu-chi-gui.s0104` | 0 | 1 | 173,868 → 404,430 | 32 → 22 | 379.723 → 280.614 | [Baseline](../../.harness-runs/local/k01-baseline-f3954f1-retry/jobs/public/d1.duyet-phieu-chi-gui.s0104__CwCC3ir/agent/trajectory.json) · [Cuối](../../.harness-runs/local/k01-v181-retry/jobs/public/d1.duyet-phieu-chi-gui.s0104__BL89kAR/agent/trajectory.json) |
| `d1.duyet-phieu-chi-gui.s0105` | 0 | 1 | 196,407 → 520,111 | 32 → 23 | 379.938 → 320.325 | [Baseline](../../.harness-runs/local/k01-baseline-f3954f1-retry/jobs/public/d1.duyet-phieu-chi-gui.s0105__SRG5fS9/agent/trajectory.json) · [Cuối](../../.harness-runs/local/k01-v181-retry/jobs/public/d1.duyet-phieu-chi-gui.s0105__Y5mZJ5J/agent/trajectory.json) |
| `d1.duyet-phieu-chi-gui.s0116` | 0 | 1 | 144,571 → 428,812 | 32 → 19 | 283.800 → 269.331 | [Baseline](../../.harness-runs/local/k01-baseline-f3954f1/jobs/public/d1.duyet-phieu-chi-gui.s0116__y2vjFx5/agent/trajectory.json) · [Cuối](../../.harness-runs/local/k01-v181-focused/jobs/public/d1.duyet-phieu-chi-gui.s0116__ukBXskF/agent/trajectory.json) |

Baseline dùng 96 yêu cầu và 1.043.461 token, tổng pha agent 514,846 giây và tổng chờ hạn mức 13,782 giây. V Swift dùng 43 yêu cầu và 443.053 token, V Flash dùng 43 và 488.747, V Pro dùng 10 và 111.661. Cả ba trial được chấm ghi 0 lỗi 429, 0 timeout API và 0 retry gateway. Cấu hình dùng `max_turns=32`, `desktop_trace_frames=true`, V Swift đầu danh sách và cho phép đổi model theo hạn mức. Mỗi request tối đa 60 giây hoặc 40 giây khi phục hồi và bị giới hạn bởi thời gian còn lại. Pha agent giới hạn 600 giây.

Ở `s0104`, OCR toàn màn hình nhận tiêu đề xác nhận nhưng bỏ sót nút nền xanh. Agent mất nhiều lượt bấm lệch trước khi lưu quyết định đầu tiên. Ở `s0105`, JSON khớp nhưng agent lặp điều hướng và chưa lưu đủ quyết định. Ở `s0116`, `apt-get install` bị ngắt ở mốc 24 giây khiến `dpkg` dang dở. OCR không có tọa độ và các lượt mở liên kết bằng nhãn liên tục thất bại. [Ảnh xác nhận s0104](../../.harness-runs/local/k01-baseline-f3954f1-retry/jobs/public/d1.duyet-phieu-chi-gui.s0104__CwCC3ir/agent/desktop-012-01-02.png)

Bộ chấm `payments` có sẵn kiểm JSON, toàn bộ diff ứng dụng và nhật ký desktop đã thu đủ. Tự chấm ground truth đạt 3/3. Fixture thêm trường hợp JSON tương đương khác thứ tự, tổng hoặc mã sai, mã trùng, thay đổi ngoài phạm vi, báo cáo thiếu và nhật ký thiếu hoặc bị cắt. Rubric giữ SHA-256 `8cb692f9ac1ebd01e4bb8bcc6daac86c6fbd83c3bdb6447ee0d8055ad57120df`, quy tắc `payments` `6642650125c8ff6fcb69cd7b5694d96b5d4776cbb6dff18fbd6d028e12202de9` và manifest ground truth `69a0ad33dc15c41d64bec0cea94f45cfd93f3313d2d837a0946c6be7edb05a68`. [Tự kiểm ground truth](../../.harness-runs/local/k01-reference-check/score.json)

0.178.0 chuẩn bị OCR tiếng Việt và tiếng Anh trong một lần cài có giới hạn thời gian. Công cụ phóng vùng liên kết OCR còn thiếu và kiểm lại đường gạch chân theo tọa độ gốc. Job tuần tự vẫn đạt 0/3. `s0104` và `s0116` có JSON đúng nhưng chưa lưu đủ quyết định. `s0105` lưu đúng cả hai quyết định nhưng báo cáo đưa thêm phiếu lịch sử của cùng phòng ban. Ảnh và trajectory cho thấy agent dùng tọa độ từ trước khi cuộn để điền mã lý do. [Điểm 0.178.0](../../.harness-runs/local/k01-v178-candidate/score.json) · [Trajectory s0104](../../.harness-runs/local/k01-v178-candidate/jobs/public/d1.duyet-phieu-chi-gui.s0104__64mVfUh/agent/trajectory.json)

0.179.0 nhận thêm ô và nút có viền, đưa tâm điều khiển cạnh ảnh hiện tại và hỗ trợ `click_control`, `fill_label`. Công cụ yêu cầu một nút duy nhất trong vùng tìm và xác định ô nhập ở bên phải nhãn trên cùng hàng trước khi gõ. Agent giữ đường dẫn ảnh ban đầu và các hàng OCR trùng phạm vi để đối chiếu trạng thái trước mọi thao tác. Bộ đọc TSV giữ dấu nháy OCR như ký tự thường để tránh nuốt các hàng kế tiếp. Phát lại ảnh baseline định vị đúng các điều khiển đã quan sát trên cả ba kiểu giao diện. Fixture giữ tọa độ pixel gốc khi phóng liên kết, đọc chữ sáng trên nút nền màu, điền đúng ô cùng hàng, phát hiện nút trùng nhãn và đọc đủ dòng TSV sau dấu nháy đứng riêng.

Lượt `s0104` trên 0.179.0 vẫn chấm 0. Agent suy đoán thiếu chữ ký khi phần cuối chứng từ nằm ngoài màn hình và mở trang xác nhận trước khi điền mã đã tính. 0.180.0 làm rõ chiều cuộn, cho phép lấy ảnh đầu và cuối chi tiết trước khi về danh sách, và nhắc đọc lại mã sau khi điền. Kết quả đầu tiên của đối chứng V Pro đạt 1. Agent lọc phòng ban, xác minh hai phiếu ban đầu đang chờ, đọc đầy đủ phần chữ ký, kiểm bảng xác nhận cho từng phiếu, đọc lại hai trạng thái và ghi JSON. [Điểm 0.179.0](../../.harness-runs/local/k01-v179-focused/score.json) · [Trajectory V Pro](../../.harness-runs/local/k01-v180-matrix-v-pro/jobs/public/d1.duyet-phieu-chi-gui.s0104__GHgmKbH/agent/trajectory.json)

### Đối chứng model trên s0104

Giả thuyết là model ảnh hưởng khả năng gắn đúng dữ kiện chứng từ với bản ghi và theo dõi việc điền, xác nhận, đọc lại. Ba lượt dùng cùng snapshot `a4b122c38ec407538ae3bed4b716597fedf3936f6825a1f85106c68f2697312b`, mỗi lượt pin đúng một model, `-n 1`, tối đa 32 yêu cầu, bật lưu ảnh và chấm cùng ground truth. Lượt Swift đầu mất tiến trình Harbor giữa pha agent. Lượt chạy lại giữ cùng mã và cấu hình, lịch sử cũ còn trong thư mục job ban đầu. [Lượt Swift bị gián đoạn](../../.harness-runs/local/k01-v180-matrix-v-swift/jobs/public/d1.duyet-phieu-chi-gui.s0104__GU8ZQWt/agent/trajectory.json)

| Model | Điểm | Pha agent (giây) | Yêu cầu | Token vào và ra | Chờ quota (giây) | 429 | Timeout |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [V Flash](../../.harness-runs/local/k01-v180-matrix-v-flash/score.json) | 0 | 361,870 | 32 | 405.773 | 216,373 | 0 | 0 |
| [V Swift](../../.harness-runs/local/k01-v180-matrix-v-swift-retry/score.json) | 0 | 394,620 | 28 | 345.619 | 194,771 | 0 | 0 |
| [V Pro](../../.harness-runs/local/k01-v180-matrix-v-pro/score.json) | 1 | 312,751 | 17 | 226.430 | 173,021 | 0 | 0 |

Flash ghi đúng JSON và thiếu một quyết định trong ứng dụng. Swift lưu đúng cả hai quyết định và thiếu phiếu được duyệt trong JSON. Pro đạt cả ba điều kiện rubric với ít yêu cầu và token hơn. Chọn `--model v-pro` cho lượt xác nhận K01. Thiết lập agent ghi `configured_initial_model` trong trajectory. Routing mặc định của harness giữ theo cấu hình gateway, còn lệnh thử K01 dùng tùy chọn pin model của `track2 local`.

Lượt xác nhận chạy `s0105` và `s0116` trong cùng job Harbor tuần tự, giữ snapshot và tùy chọn của V Pro. Báo cáo gộp 0.180.0 đạt 2/3. `s0105` đạt 1 sau khi ghi đúng JSON và lưu cả hai phiếu. Lời gọi cuối timeout sau khi tệp đã được kiểm, Harbor vẫn thu đủ artifact. `s0116` mất nhiều lượt phóng lại cùng ảnh, sau đó OCR tìm thấy đồng thời mã trạng thái trong menu và chú thích. Lượt chạy dừng khi ứng dụng hiển thị hai ô đã sửa cùng nút Lưu có số lượng thay đổi. Chưa có quyết định lưu. [Điểm gộp 0.180.0](../../.harness-runs/local/k01-v180-combined/score.json) · [Trajectory s0105](../../.harness-runs/local/k01-v180-confirm/jobs/public/d1.duyet-phieu-chi-gui.s0105__xa4kmXj/agent/trajectory.json) · [Ảnh s0116 trước khi hết ngân sách](../../.harness-runs/local/k01-v180-confirm/jobs/public/d1.duyet-phieu-chi-gui.s0116__S9CsGt9/agent/desktop-024-01-01.png)

0.181.0 đối chiếu vị trí OCR trước và sau khi mở menu, rồi chọn nhãn xuất hiện trong menu. Fixture kiểm một nút tùy chọn hợp lệ cạnh chú thích trùng mã và trường hợp chỉ thấy chú thích. Điều phối nhắc chuyển sang lưu và đọc lại khi đã có đủ bằng chứng hình ảnh. Khi hình vẫn thiếu vùng cần xét, nhắc chụp lại sau khi cuộn hoặc đổi cỡ trang.

`s0116` đạt 1 ở lượt riêng 0.181.0. Agent lọc phạm vi, đọc ảnh đầu và cuối từng chi tiết, thay trạng thái và mã trên bảng, đọc thông báo có hai thay đổi đã lưu, ghi rồi đọc lại JSON. Lượt dùng 19 yêu cầu V Pro, 269.331 token, 247,057 giây chờ quota, không lỗi 429 và không timeout. Pha agent mất 428,812 giây. Hai biến thể `s0104` và `s0105` được chạy xác nhận lại với đúng SHA-256 mã `e33b3bc91f4756922048ebd76c23399d8c1d86d5309c3c711020cb960ae7bec6`. [Điểm s0116](../../.harness-runs/local/k01-v181-focused/score.json) · [Trajectory](../../.harness-runs/local/k01-v181-focused/jobs/public/d1.duyet-phieu-chi-gui.s0116__ukBXskF/agent/trajectory.json)

Lượt xác nhận đầu của 0.181.0 lưu một quyết định mỗi trial và chưa tạo JSON ở cả `s0104` lẫn `s0105`. Pha agent lần lượt mất 531,384 giây và 531,793 giây với 28 yêu cầu mỗi trial. `s0104` gặp một lỗi 429 và chờ quota 292,832 giây. `s0105` gặp một timeout và chờ quota 392,103 giây. Hai trial được thử lại tuần tự từ snapshot đã lưu. [Điểm gộp trước retry](../../.harness-runs/local/k01-v181-final/score.json)

Ba trial được chọn ở bản cuối dùng 64 yêu cầu V Pro và 870.270 token, với tổng pha agent 1.353,353 giây và tổng chờ quota 870,794 giây. Cả ba trial được chọn ghi 0 lỗi 429, 0 timeout và 0 retry gateway. Tất cả job 0.181.0 của K01 chạy với `-n 1`, `max_turns=32`, `desktop_trace_frames=true` và `--model v-pro`. Các job `focused`, `confirm` và `retry` lần lượt mất 454,883, 1.126,708 và 985,493 giây tính cả các pha Harbor. Báo cáo gộp kiểm cùng gateway, danh sách model, tham số agent và SHA-256 mã nguồn. Trajectory ghi `configured_initial_model` cho toàn bộ yêu cầu được chấm.

Đối chứng ba model được đo trên 0.180.0. 0.181.0 giữ nguyên gateway, giới hạn và điều phối model. Bản sửa tập trung vào việc nhận diện mục trong menu và dùng lại ảnh đã đọc. Cả ba biến thể được xác nhận lại bằng V Pro trực tiếp trên 0.181.0. So sánh Swift và Flash trên 0.181.0 và chạy cả ba biến thể K01 ở `-n 2` trên bản cuối còn chưa được xác minh. Lỗi cấp subnet ở job đầu là căn cứ dùng `-n 1`.

335 ca harness và 49 ca chấm host đạt trên mã cuối. Wheel dựng offline, có 17 mô-đun Python khớp từng byte với snapshot Harbor. Bộ nhận diện hình chữ nhật có thể báo nhầm ô bảng thành ô nhập ở mức thu nhỏ. Trên `s0105`, trajectory cho thấy agent kiểm ảnh và bấm tọa độ nút để xử lý điều khiển nhỏ. Trên `s0116`, một menu vẫn có hai tọa độ OCR khả dĩ, nên công cụ trả cả hai để agent đối chiếu ảnh trước khi chọn và lưu.

Ca hồi quy K02 `d2.duyet-chi-quy.s0101` đạt 1 trên cùng snapshot 0.181.0. Ca này từng đạt 1 trên 0.147.0 và đi qua bộ đọc TSV OCR dùng chung qua `view_screen` và `apply_screen_decisions`. Bộ chấm xác nhận năm quyết định và báo cáo JSON. Job chạy `-n 1`, pha agent 176,952 giây, 11 yêu cầu và 277.621 token với cấu hình model của lượt K02 trước đó. Có 0 lỗi 429, timeout và retry gateway. [Điểm hồi quy](../../.harness-runs/local/k01-v181-k02-regression/score.json) · [Trajectory hồi quy](../../.harness-runs/local/k01-v181-k02-regression/jobs/public/d2.duyet-chi-quy.s0101__EdxW3ff/agent/trajectory.json)

Các tệp đổi gồm `src/personal_harness/container_reader.py`, `src/personal_harness/minimal_harness.py`, `src/personal_harness/remote_desktop.py`, `tests/test_approval_workflows.py`, `local_eval/test_payments.py`, `PUBLIC_TASKS.md` và `EXPERIMENT.md`. SHA-256 mã baseline là `1d41e5e985defd786482ff680b0ed637a5c04141f41c60c5ffa25f8fb2e72bbf`. SHA-256 mã cuối là `e33b3bc91f4756922048ebd76c23399d8c1d86d5309c3c711020cb960ae7bec6`.

### Tái lập K01

Chạy từ gốc repo trong WSL với môi trường Python của Track 2. Nếu Docker còn đủ subnet, job đầu thu cả ba điểm ở `-n 2`. Khi gặp lỗi như lượt đã ghi, chạy lại riêng hai biến thể bị ảnh hưởng rồi gộp cả hai job. Các lệnh dưới dùng snapshot đã lưu của từng cấu hình.

```bash
runs=.harness-runs/local
baseline_src="$runs/k01-baseline-f3954f1/agent-src/personal_harness"
candidate_src="$runs/k01-v180-matrix-v-pro/agent-src/personal_harness"
opts=(--ak max_turns=32 --ak desktop_trace_frames=true)
tasks=(--task d1.duyet-phieu-chi-gui.s0104 --task d1.duyet-phieu-chi-gui.s0105 --task d1.duyet-phieu-chi-gui.s0116)
python local_eval/track2 local run -n 2 "${opts[@]}" --agent-source "$baseline_src" \
  --name k01-baseline-repro "${tasks[@]}"
python local_eval/track2 local run -n 1 "${opts[@]}" --agent-source "$baseline_src" \
  --name k01-baseline-retry-repro --task d1.duyet-phieu-chi-gui.s0104 --task d1.duyet-phieu-chi-gui.s0105
python local_eval/track2 local score --latest-completed --name k01-baseline-rescore \
  --job "$runs/k01-baseline-f3954f1/jobs/public" --job "$runs/k01-baseline-f3954f1-retry/jobs/public" "${tasks[@]}"
for model in v-pro v-swift v-flash; do
  python local_eval/track2 local run -n 1 "${opts[@]}" --agent-source "$candidate_src" \
    --model "$model" --name "k01-matrix-$model-repro" --task d1.duyet-phieu-chi-gui.s0104
done
python local_eval/track2 local run -n 1 "${opts[@]}" --agent-source "$candidate_src" \
  --model v-pro --name k01-confirm-repro --task d1.duyet-phieu-chi-gui.s0105 --task d1.duyet-phieu-chi-gui.s0116
final_src="$runs/k01-v181-focused/agent-src/personal_harness"
python local_eval/track2 local run -n 1 "${opts[@]}" --agent-source "$final_src" \
  --model v-pro --name k01-v181-repro "${tasks[@]}"
python local_eval/track2 local score --latest-completed --name k01-v181-rescore \
  --job "$runs/k01-v181-focused/jobs/public" --job "$runs/k01-v181-confirm/jobs/public" \
  --job "$runs/k01-v181-retry/jobs/public" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --agent-source "$final_src" \
  --task d2.duyet-chi-quy.s0101 --name k01-v181-k02-regression-repro
PYTHONPATH=src python -m unittest discover -s tests
python -m unittest discover -s local_eval
```

## 2026-12-28 · K22 · Hồ sơ dự thầu

K22 tăng từ **2/3 (66,7%)** lên **3/3 (100%)** trên harness **0.177.0**. Hai job dùng cùng snapshot mã nguồn, gateway, danh sách model và tùy chọn agent. Chấm gộp bằng `track2 local score --latest-completed`. Bộ chấm xác nhận báo cáo JSON, toàn bộ diff hộp thư, tên và checksum của 11 PDF nộp, và checksum của toàn bộ cây hồ sơ nguồn. [Điểm baseline](../../.harness-runs/local/k22-baseline-v174-recovered/score.json) · [Điểm cuối](../../.harness-runs/local/k22-v177-final/score.json)

| Task | Baseline | Cuối | Pha agent baseline → cuối (giây) | Yêu cầu baseline → cuối | Token baseline → cuối | Kết quả lưu |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| [`d5.ho-so-du-thau.s0100`](../../.harness-runs/local/k22-v177-focused/jobs/public/d5.ho-so-du-thau.s0100__ji2JcPf/agent/trajectory.json) | 1 | 1 | 264,695 → 42,741 | 12 → 1 | 244.247 → 2.656 | 4 PDF, 1 thư |
| [`d5.ho-so-du-thau.s0101`](../../.harness-runs/local/k22-v177-confirmation/jobs/public/d5.ho-so-du-thau.s0101__9H3ujBU/agent/trajectory.json) | 1 | 1 | 459,888 → 55,094 | 27 → 1 | 606.865 → 8.620 | 4 PDF, 1 thư |
| [`d5.ho-so-du-thau.s0104`](../../.harness-runs/local/k22-v177-confirmation/jobs/public/d5.ho-so-du-thau.s0104__ZFzGwG9/agent/trajectory.json) | 0 | 1 | 380,151 → 5,987 | 25 → 1 | 504.872 → 2.578 | 3 PDF, 1 thư |

Baseline 0.174.0 chạy đủ ba task ở `-n 2` trước khi thay mã harness đang dùng. Job đầu bị gián đoạn và job kế tiếp gặp giới hạn subnet của Docker. Tôi dừng các container còn sót của job bị gián đoạn để giải phóng hai mạng của K22, rồi đo lại cả ba task với cùng snapshot và cấu hình. Ở ca `s0104`, thư cuối cùng đã gửi đúng. JSON ghi mã nội bộ của tài liệu như `HDTT-02` vào trường cần mã loại `HDTT`, và một tên PDF có tiền tố `63_` thay vì `03_`. Cây hồ sơ nguồn giữ nguyên. [Trajectory baseline s0104](../../.harness-runs/local/k22-baseline-v174-recovered/jobs/public/d5.ho-so-du-thau.s0104__nbNyR5w/agent/trajectory.json) · [Job lỗi tạo mạng](../../.harness-runs/local/k22-baseline-v174-complete/score.json)

Luồng mới mở thư mời, phụ lục và công văn làm rõ cùng gói qua liên kết hoặc route quan sát trên giao diện. Model chép mã loại, tên tệp nộp, ngày mở thầu chính thức, ngưỡng nghiệm thu và số ngày hiệu lực từ hàng có dấu tích. Harness đối chiếu tiêu đề tài liệu với danh mục, kiểm điều kiện kỹ thuật rồi tính hạn, gộp bản trùng nội dung và xác minh checksum sau sao chép. Harness ghi JSON và đọc lại thư đã gửi theo người nhận, mã thư gốc và số lần gửi. Form hai bước kiểm bốn trường trên trang xem trước. Giao diện JSON còn cho phép đọc lại nội dung thư. [Tự kiểm ground truth](../../.harness-runs/local/k22-reference-check/score.json)

Lượt 0.175.0 dừng sau khi phát hiện bộ điều phối truyền 8 trang vào công cụ chỉ nhận tối đa 6. 0.176.0 sửa giới hạn và đạt `s0104` rồi `s0101`. Lượt ERP phát hiện script có route nhưng thiếu trường `actions`. 0.177.0 tiếp tục tìm form HTML đã thấy khi script không cung cấp hành động. [Lượt 0.175.0](../../.harness-runs/local/k22-v175-focused/score.json) · [Lượt 0.176.0 trên hai ca scan](../../.harness-runs/local/k22-v176-confirmation/score.json)

Job baseline mất 701,972 giây. Bản cuối mất 64,028 giây cho `s0100` ở `-n 1` và 81,733 giây cho hai biến thể còn lại ở `-n 2`. Tổng thời gian pha agent giảm từ 1.104,734 xuống 103,822 giây. Tổng chờ quota theo trial giảm từ 585,116 xuống 0,000 giây. Cả hai bản dùng `max_turns=32`, ngân sách pha agent 600 giây mỗi task, timeout tối đa 60 giây mỗi request hoặc 40 giây khi phục hồi, và tối đa hai retry liên tiếp trong thời gian còn lại. Hai bản ghi 0 lỗi 429, 0 timeout API và 0 retry.

| Model | Yêu cầu baseline → cuối | Token baseline → cuối |
| --- | ---: | ---: |
| V Swift | 24 → 3 | 484.155 → 13.854 |
| V Flash | 28 → 0 | 618.200 → 0 |
| V Pro | 12 → 0 | 253.629 → 0 |
| **Tổng** | **64 → 3** | **1.355.984 → 13.854** |

Trajectory ghi cả ba lượt cuối dùng V Swift với lý do `gateway_default`. Routing giữ theo cấu hình hiện có. Lỗi được xác định ở phép đối chiếu danh mục, tham số lập chỉ mục và nhận diện form. Đối chứng 0.66.0 dùng luồng đọc và ghi cũ nên chỉ được giữ làm lịch sử.

329 kiểm thử harness và 49 kiểm thử host đạt. Fixture kiểm việc áp dụng hàng có dấu tích, tính hạn theo ngày cấp, tách hồ sơ hết hạn khỏi hồ sơ trượt điều kiện kỹ thuật, xác minh trang xác nhận, chống gửi thư trùng và đọc form khi script thiếu metadata. Bộ chấm host được thử với JSON tương đương, gói sai tên hoặc sai nội dung, cây nguồn bị sửa, thư sai hoặc trùng và gói bị thiếu. Lượt phát lại cách ly trên ba giao diện cho JSON và checksum của 11 PDF khớp tham chiếu. Wheel dựng được bằng `uv build --wheel --offline`. Hộp thư có nhiều thư mời gốc và quy tắc chọn giữa nhiều tài liệu cùng loại còn hiệu lực chưa được xác minh trên Harbor.

Ca hồi quy K21 `d5.tra-cuu-bao-hanh.s0103` đi qua cùng nhánh điều phối giao dịch web và đạt 1 trên snapshot 0.177.0. Agent đọc lại hai thư và hai phiếu đã đóng. Pha agent mất 5,197 giây với một yêu cầu V Pro và 1.901 token, tại `-n 1`. [Điểm hồi quy](../../.harness-runs/local/k22-v177-k21-regression/score.json) · [Trajectory hồi quy](../../.harness-runs/local/k22-v177-k21-regression/jobs/public/d5.tra-cuu-bao-hanh.s0103__B8PLTh6/agent/trajectory.json)

Các tệp đổi cho K22 gồm `src/personal_harness/minimal_harness.py`, `src/personal_harness/web_tenders.py`, `tests/test_agent_runtime.py`, `tests/test_web_tenders.py`, `local_eval/test_web.py`, `PUBLIC_TASKS.md` và `EXPERIMENT.md`. SHA-256 mã baseline là `21048f258fc0649ae39dc241981239947befe7d3a11082e5d2edf28135f379b7`. Mã cuối là `1d41e5e985defd786482ff680b0ed637a5c04141f41c60c5ffa25f8fb2e72bbf`. Hai bản dùng cùng manifest ground truth `afd269d4fa82de053eeb12ec9ba22966f58f8b6d9f099afaa1ec40383c5fdac2`, rubric chung `8cb692f9ac1ebd01e4bb8bcc6daac86c6fbd83c3bdb6447ee0d8055ad57120df` và rubric web `77bc8b4acf13b6ef04649d55de0572391357078dafa4043af52879f8eeb0e198`.

Chạy từ gốc repo trong WSL bằng Python của Track 2.

```bash
runs=.harness-runs/local
gt=ground-truth/public-web-100
tasks=(--task d5.ho-so-du-thau.s0100 --task d5.ho-so-du-thau.s0101 --task d5.ho-so-du-thau.s0104)
final_src="$runs/k22-v177-focused/agent-src/personal_harness"
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k22-baseline-repro \
  --ground-truth "$gt" --agent-source "$runs/k22-baseline-v174-recovered/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k22-focused-repro \
  --ground-truth "$gt" --agent-source "$final_src" --task d5.ho-so-du-thau.s0100
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k22-confirmation-repro \
  --ground-truth "$gt" --agent-source "$final_src" --task d5.ho-so-du-thau.s0101 --task d5.ho-so-du-thau.s0104
python local_eval/track2 local score --latest-completed --name k22-rescore --ground-truth "$gt" \
  --job "$runs/k22-v177-focused/jobs/public" --job "$runs/k22-v177-confirmation/jobs/public" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k22-k21-regression-repro \
  --ground-truth "$gt" --agent-source "$final_src" --task d5.tra-cuu-bao-hanh.s0103
PYTHONPATH=src python -m unittest discover -s tests
python -m unittest discover -s local_eval
```

## 2026-12-28 · K21 · Tra cứu bảo hành và trả lời khách hàng

K21 tăng từ **2/3 (66,7%)** lên **3/3 (100%)** trên harness **0.174.0**. `track2 local score --latest-completed` gộp lượt sửa ca 25 yêu cầu và lượt xác nhận hai biến thể còn lại. Hai job dùng cùng mã nguồn, gateway, danh sách model và tùy chọn agent. Bộ chấm host xác nhận báo cáo, toàn bộ diff ứng dụng và checksum workbook nguồn ở cả ba biến thể. [Điểm baseline](../../.harness-runs/local/k21-baseline-v173/score.json) · [Điểm cuối](../../.harness-runs/local/k21-v174-final/score.json)

| Task | Baseline | Cuối | Pha agent baseline → cuối (giây) | Yêu cầu baseline → cuối | Token baseline → cuối | Thư và phiếu đã đọc lại |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| [`d5.tra-cuu-bao-hanh.s0101`](../../.harness-runs/local/k21-v174-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__xc49jQf/agent/trajectory.json) | 0 | 1 | 477,442 → 33,884 | 32 → 1 | 710.197 → 7.546 | 25 thư, 25 phiếu đã đóng |
| [`d5.tra-cuu-bao-hanh.s0102`](../../.harness-runs/local/k21-v174-confirmation/jobs/public/d5.tra-cuu-bao-hanh.s0102__PpHvUv6/agent/trajectory.json) | 1 | 1 | 119,506 → 7,849 | 8 → 1 | 120.421 → 1.540 | 1 thư, 1 phiếu đã đóng |
| [`d5.tra-cuu-bao-hanh.s0103`](../../.harness-runs/local/k21-v174-confirmation/jobs/public/d5.tra-cuu-bao-hanh.s0103__EN9U3CN/agent/trajectory.json) | 1 | 1 | 121,583 → 8,800 | 7 → 1 | 141.802 → 1.860 | 2 thư, 2 phiếu đã đóng |

Baseline 0.173.0 chạy đủ ba task ở `-n 2` trước khi đổi mã harness. `s0101` tải tem và đối chiếu ngày, SKU, số tháng qua nhiều lượt. Các lần gọi `build_json` cuối gặp lỗi thực thi hoặc thiếu khóa báo cáo, và agent hết 32 lượt. Diff rỗng và chưa có `answer.json`, còn workbook nguồn giữ nguyên. Hai biến thể ít yêu cầu hơn đạt điểm ở baseline. [Trajectory baseline `s0101`](../../.harness-runs/local/k21-baseline-v173/jobs/public/d5.tra-cuu-bao-hanh.s0101__WasJyEr/agent/trajectory.json)

Luồng mới duyệt danh sách phiếu đang mở, kiểm mã phiếu và đơn ở cả trang chi tiết lẫn thư gốc, rồi đọc ngày giao và SKU từ đúng đơn. Serial trong thân thư được trích theo nhãn. Với PDF scan, harness xác định hàng có dấu tích và ghép riêng các hàng đã chọn kèm mã phiếu. Model đọc các serial còn thiếu và chính sách scan. Harness lấy số tháng và lịch sử từ snapshot workbook, tính hạn theo tháng lịch, áp mốc đổi mới và hợp nhất khoảng sửa được gia hạn. Trên Harbor, ca 25 tem dùng ba ảnh ghép và một ảnh chính sách trong cùng yêu cầu model. Harness đọc lại người nhận, tiêu đề và mã thư gốc từ danh sách thư đi, đọc trạng thái phiếu sau cập nhật, rồi ghi JSON. Bộ chấm xác minh cả nội dung hai dòng bắt buộc trong thư và việc giữ nguyên các phiếu ngoài phạm vi. [Tự kiểm ground truth](../../.harness-runs/local/k21-reference-check/score.json)

Job baseline kéo dài 517,370 giây. Bản cuối mất 53,962 giây cho `s0101` ở `-n 1` và 38,084 giây cho hai biến thể còn lại ở `-n 2`. Tổng thời gian pha agent giảm từ 718,531 xuống 50,533 giây và tổng thời gian chờ quota theo trial giảm từ 415,561 xuống 0,001 giây. Hai phiên bản dùng `max_turns=32`, ngân sách 600 giây mỗi task, timeout tối đa 60 giây mỗi request hoặc 40 giây khi phục hồi, và tối đa hai retry liên tiếp trong phần thời gian còn lại.

| Model | Yêu cầu baseline → cuối | Token baseline → cuối |
| --- | ---: | ---: |
| V Swift | 18 → 1 | 357.426 → 1.540 |
| V Flash | 19 → 0 | 409.845 → 0 |
| V Pro | 10 → 2 | 205.149 → 9.406 |
| **Tổng** | **47 → 3** | **972.420 → 10.946** |

Baseline và bản cuối ghi 0 lỗi 429, 0 timeout API và 0 retry. Bản cuối dùng V Pro theo nhánh hiện có cho nguồn ảnh ở `s0101` và `s0103`, với lý do `specialist_for_observed_image` trong trajectory. Ca đọc serial từ thân thư dùng V Swift theo nhánh web. K21 giữ routing hiện có, với các lượt thử tập trung vào việc thu và ghép bằng chứng, tính hạn và thực thi theo lô.

324 kiểm thử harness và 49 kiểm thử host đạt. Fixture gồm mốc đổi mới gần nhất, khoảng sửa chồng lấn, ghi chú loại trừ, hạn đúng bằng ngày xử lý, đơn chưa giao, serial thiếu, thư trùng, trạng thái phiếu, báo cáo bị thiếu và workbook bị sửa. Fixture container cách ly ghép đủ 25 tem thành ba ảnh trong 13,65 giây. Lượt phát lại với serial và quy chế đã đọc kiểm 28/28 mục báo cáo trên giao diện ERP và trang quản trị. `uv build --wheel --offline` đóng gói được module mới. Hồi quy ngoài K21 dùng ca K20 `d6.hoan-tien.s0101`, đi qua bộ điều phối giao dịch web vừa mở rộng, và đạt 1 với một yêu cầu V Swift, 1.661 token trong pha agent 4,758 giây. Cả 28 yêu cầu trong các lượt Harbor đều thuộc đơn đã giao. Ca đơn chưa giao được kiểm bằng fixture. Chính sách scan nhiều trang và hồ sơ có nhiều SKU chưa được xác minh trên Harbor. [Điểm hồi quy](../../.harness-runs/local/k21-v174-k20-regression/score.json) · [Trajectory hồi quy](../../.harness-runs/local/k21-v174-k20-regression/jobs/public/d6.hoan-tien.s0101__Jf5wnAj/agent/trajectory.json)

Các tệp thay đổi cho K21 gồm `src/personal_harness/minimal_harness.py`, `src/personal_harness/web_warranties.py`, `tests/test_agent_runtime.py`, `tests/test_web_warranties.py`, `local_eval/test_web.py` và `PUBLIC_TASKS.md`. SHA-256 mã baseline là `99f233cbd09167b06bd70cb2f7c85ed29c600049a03fa2337d423073a1f36e82`. Mã cuối là `21048f258fc0649ae39dc241981239947befe7d3a11082e5d2edf28135f379b7`. Hai phiên bản dùng chung manifest ground truth `afd269d4fa82de053eeb12ec9ba22966f58f8b6d9f099afaa1ec40383c5fdac2`, rubric chung `8cb692f9ac1ebd01e4bb8bcc6daac86c6fbd83c3bdb6447ee0d8055ad57120df` và rubric web `77bc8b4acf13b6ef04649d55de0572391357078dafa4043af52879f8eeb0e198`.

Chạy từ gốc repo trong WSL bằng Python của Track 2.

```bash
runs=.harness-runs/local
gt=ground-truth/public-web-100
tasks=(--task d5.tra-cuu-bao-hanh.s0101 --task d5.tra-cuu-bao-hanh.s0102 --task d5.tra-cuu-bao-hanh.s0103)
final_src="$runs/k21-v174-focused/agent-src/personal_harness"
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k21-baseline-repro \
  --ground-truth "$gt" --agent-source "$runs/k21-baseline-v173/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k21-focused-repro \
  --ground-truth "$gt" --agent-source "$final_src" --task d5.tra-cuu-bao-hanh.s0101
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k21-confirmation-repro \
  --ground-truth "$gt" --agent-source "$final_src" --task d5.tra-cuu-bao-hanh.s0102 --task d5.tra-cuu-bao-hanh.s0103
python local_eval/track2 local score --latest-completed --name k21-rescore --ground-truth "$gt" \
  --job "$runs/k21-v174-focused/jobs/public" --job "$runs/k21-v174-confirmation/jobs/public" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k21-k20-regression-repro \
  --ground-truth "$gt" --agent-source "$final_src" --task d6.hoan-tien.s0101
PYTHONPATH=src python -m unittest discover -s tests
python -m unittest discover -s local_eval
```

## 2026-12-28 · K20 · Hoàn tiền theo từng sản phẩm

K20 tăng từ **3/5 (60%)** lên **5/5 (100%)** trên harness **0.173.0**. `track2 local score --latest-completed` gộp job sửa `s0106` và job xác nhận bốn biến thể còn lại. Hai job có cùng mã nguồn, gateway, danh sách model và tùy chọn agent. Bộ chấm kiểm báo cáo, từng phiếu hoàn, nhật ký lập phiếu và các thay đổi ngoài phạm vi. [Điểm baseline](../../.harness-runs/local/k20-baseline-v170/score.json) · [Điểm cuối](../../.harness-runs/local/k20-v173-final/score.json)

| Task | Baseline | Cuối | Pha agent baseline → cuối (giây) | Yêu cầu baseline → cuối | Token baseline → cuối | Kết quả đã lưu |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| [`d6.hoan-tien.s0100`](../../.harness-runs/local/k20-v173-confirmation/jobs/public/d6.hoan-tien.s0100__LexC675/agent/trajectory.json) | 1 | 1 | 64,735 → 2,157 | 9 → 1 | 118.416 → 1.511 | Từ chối vì chưa giao, 0 phiếu |
| [`d6.hoan-tien.s0101`](../../.harness-runs/local/k20-v173-confirmation/jobs/public/d6.hoan-tien.s0101__QFF79q8/agent/trajectory.json) | 0 | 1 | 358,224 → 3,363 | 23 → 1 | 427.920 → 1.661 | 2 phiếu, 4.265.000 đ gồm phí vận chuyển |
| [`d6.hoan-tien.s0105`](../../.harness-runs/local/k20-v173-confirmation/jobs/public/d6.hoan-tien.s0105__v4bEmgf/agent/trajectory.json) | 0 | 1 | 170,202 → 2,990 | 11 → 1 | 191.015 → 1.660 | 1 phiếu, 1.150.000 đ, từ chối dòng quá hạn |
| [`d6.hoan-tien.s0106`](../../.harness-runs/local/k20-v173-focused/jobs/public/d6.hoan-tien.s0106__4xDvAi8/agent/trajectory.json) | 1 | 1 | 203,547 → 2,019 | 15 → 1 | 256.333 → 1.669 | 1 phiếu, 1.290.000 đ, giữ nguyên khoản đã hoàn |
| [`d6.hoan-tien.s0115`](../../.harness-runs/local/k20-v173-confirmation/jobs/public/d6.hoan-tien.s0115__89Eaewv/agent/trajectory.json) | 1 | 1 | 79,015 → 3,222 | 7 → 1 | 103.881 → 1.565 | Từ chối vì quá hạn, 0 phiếu |

Baseline 0.170.0 chạy đủ năm task ở `-n 2` trước khi thay mã. `s0101` ghi phiếu cho máy hút bụi trước khi tính điều kiện cộng phí vận chuyển, rồi lập thêm một phiếu cho cùng sản phẩm. Diff có ba phiếu và tổng trong JSON sai. `s0105` hoàn thêm máy ép khi đã qua 4 ngày làm việc, vượt hạn 3 ngày của nhóm đồ điện cầm tay. Báo cáo ghi hoàn toàn bộ. [Trajectory baseline `s0101`](../../.harness-runs/local/k20-baseline-v170/jobs/public/d6.hoan-tien.s0101__XQrT2w4/agent/trajectory.json) · [Trajectory baseline `s0105`](../../.harness-runs/local/k20-baseline-v170/jobs/public/d6.hoan-tien.s0105__gP6N2NF/agent/trajectory.json)

0.171.0 đọc được nguồn ở hai ca lỗi nhưng model trích tên đầy đủ từ danh mục thay cho cụm tên trong phiếu, nên bước kiểm căn cứ từ chối kế hoạch. Hai ca sau đó chuyển sang công cụ web chung và đạt 0/2. 0.172.0 ghép cụm tên trong yêu cầu với SKU và trích câu mô tả trước khi gọi model. Bốn biến thể đạt. Ở `s0106`, model phân loại đúng cả hai sản phẩm nhưng đánh dấu lô không hỗ trợ khi đã có một phiếu hoàn dương. 0.173.0 thu hẹp đầu vào model về nội dung yêu cầu và các dòng đã ghép, cùng lược đồ phân loại theo SKU. Harness kiểm lịch sử hoàn và tự quyết định đủ điều kiện. [0.171.0](../../.harness-runs/local/k20-v171-focused/score.json) · [0.172.0, ca lỗi](../../.harness-runs/local/k20-v172-focused/score.json) · [0.172.0, xác nhận](../../.harness-runs/local/k20-v172-confirmation/score.json)

Luồng mới đọc ngày giao và ngày gửi từ ứng dụng, rồi áp hạn đọc từ PDF, gồm ngày làm việc, ngày nghỉ và trường hợp tính cả ngày giao. Harness tính tiền từ đơn giá và số lượng, kiểm phiếu hoàn trước đó và áp ngoại lệ phí vận chuyển theo chính sách. Công cụ lập mỗi SKU được duyệt một phiếu qua API quan sát từ giao diện hoặc form HTML. Form hai bước kiểm mã đơn, SKU, số tiền, lý do và ghi chú trước khi xác nhận. Sau lần ghi, công cụ đọc lại đúng phiếu mới cùng các dòng và phiếu cũ của đơn. Harness đọc lại trạng thái yêu cầu hỗ trợ, rồi ghi JSON theo tổng đã xác minh. Bộ chấm xác nhận bốn phiếu mới trên ba đơn và diff rỗng ở hai ca từ chối. [Tự kiểm ground truth](../../.harness-runs/local/k20-reference-check/score.json)

Baseline mất 496,708 giây. Hai job bản cuối mất 19,237 giây ở `-n 1` cho `s0106` và 49,472 giây ở `-n 2` cho bốn ca còn lại. Tổng thời gian pha agent của năm task giảm từ 875,723 xuống 13,751 giây. Tổng chờ quota theo trial giảm từ 592,205 xuống 0,000 giây theo độ chính xác của báo cáo. Cả baseline và bản cuối dùng `max_turns=32`, ngân sách 600 giây mỗi task, timeout request tối đa 60 giây và 40 giây khi phục hồi. Harness giới hạn hai retry liên tiếp trong ngân sách còn lại.

| Model | Yêu cầu baseline → cuối | Token baseline → cuối |
| --- | ---: | ---: |
| V Swift | 22 → 5 | 373.528 → 8.066 |
| V Flash | 28 → 0 | 464.999 → 0 |
| V Pro | 15 → 0 | 259.038 → 0 |
| **Tổng** | **65 → 5** | **1.097.565 → 8.066** |

Baseline và bản cuối ghi 0 lỗi 429, 0 timeout API và 0 retry. Cả năm lượt cuối dùng V Swift mặc định do gateway cung cấp, với lý do `gateway_default` trong trajectory. Đối chiếu giữa 0.171.0, 0.172.0 và 0.173.0 kiểm cách ghép căn cứ và giới hạn đầu vào phân loại. K20 giữ cấu hình routing và dùng số đo model từ các job K20.

318 kiểm thử harness và 48 kiểm thử host đạt. Fixture bao phủ ngày làm việc và ngày lịch, quà tặng, phí vận chuyển, phiếu cũ 0 đồng hoặc số dương, thiếu căn cứ, form xác nhận và đọc lại phiếu. Fixture chấm host kiểm mã đơn, SKU, tiền, lý do, mã yêu cầu, phiếu trùng, thay đổi ngoài phạm vi và bằng chứng bị thiếu. Hồi quy Harbor chọn K19 `d6.ap-dung-ma-giam-gia.s0105` vì đi qua phần đọc trang và điều phối giao dịch HTML vừa tách dùng chung. Ca này đạt 1 trên cùng snapshot, ghi một yêu cầu model, 1.985 token và pha agent 5,034 giây. `uv build --wheel --offline` đóng gói được hai module mới. Ca giao sai hàng được kiểm bằng fixture. Hoàn một phần số lượng trên cùng SKU, nhiều lý do từ chối và giao diện khác chưa được xác nhận trên Harbor trong Goal này. [Điểm hồi quy K19](../../.harness-runs/local/k20-v173-k19-regression/score.json) · [Trajectory hồi quy](../../.harness-runs/local/k20-v173-k19-regression/jobs/public/d6.ap-dung-ma-giam-gia.s0105__M35jkmQ/agent/trajectory.json)

Các tệp thay đổi cho K20 gồm `src/personal_harness/minimal_harness.py`, `src/personal_harness/web_refunds.py`, `src/personal_harness/web_shop.py`, `src/personal_harness/web_promotions.py`, `tests/test_agent_runtime.py`, `tests/test_web_refunds.py`, `tests/test_web_promotions.py`, `local_eval/test_web.py` và `PUBLIC_TASKS.md`. SHA-256 mã baseline là `ae4c6e62a031d0c55ec333f20a1c1fa12bddfada2fbd63016f2814f8dfbd4d5d`. Mã cuối là `99f233cbd09167b06bd70cb2f7c85ed29c600049a03fa2337d423073a1f36e82`. Manifest ground truth `afd269d4fa82de053eeb12ec9ba22966f58f8b6d9f099afaa1ec40383c5fdac2`, rubric chung `8cb692f9ac1ebd01e4bb8bcc6daac86c6fbd83c3bdb6447ee0d8055ad57120df` và rubric web `77bc8b4acf13b6ef04649d55de0572391357078dafa4043af52879f8eeb0e198` khớp giữa baseline và bản cuối.

Chạy từ gốc repo trong WSL bằng Python của Track 2.

```bash
runs=.harness-runs/local
gt=ground-truth/public-web-100
tasks=(--task d6.hoan-tien.s0100 --task d6.hoan-tien.s0101 --task d6.hoan-tien.s0105
       --task d6.hoan-tien.s0106 --task d6.hoan-tien.s0115)
final_src="$runs/k20-v173-focused/agent-src/personal_harness"
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k20-baseline-repro \
  --ground-truth "$gt" --agent-source "$runs/k20-baseline-v170/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k20-focused-repro \
  --ground-truth "$gt" --agent-source "$final_src" --task d6.hoan-tien.s0106
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k20-confirmation-repro \
  --ground-truth "$gt" --agent-source "$final_src" --task d6.hoan-tien.s0100 \
  --task d6.hoan-tien.s0101 --task d6.hoan-tien.s0105 --task d6.hoan-tien.s0115
python local_eval/track2 local score --latest-completed --name k20-rescore --ground-truth "$gt" \
  --job "$runs/k20-v173-focused/jobs/public" --job "$runs/k20-v173-confirmation/jobs/public" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k20-k19-regression-repro \
  --ground-truth "$gt" --agent-source "$final_src" --task d6.ap-dung-ma-giam-gia.s0105
PYTHONPATH=src python -m unittest discover -s tests
python -m unittest discover -s local_eval
```

## 2026-12-28 · K19 · Áp mã giảm giá theo thể lệ

K19 tăng từ **1/4 (25%)** lên **4/4 (100%)**. Bốn task bản cuối chạy trong một job Harbor trên harness **0.170.0**, với container, artifact, log và trajectory riêng cho từng task. Bộ chấm host xác nhận đủ báo cáo JSON và đúng toàn bộ diff ứng dụng cho cả bốn task. Lượt chấm lại artifact cuối cũng đạt 4/4. [Điểm baseline](../../.harness-runs/local/k19-baseline-v169/score.json) · [Điểm cuối](../../.harness-runs/local/k19-v170/score.json) · [Điểm chấm lại](../../.harness-runs/local/k19-final-audit/score.json)

| Task | Baseline | Cuối | Pha agent baseline → cuối (giây) | Yêu cầu baseline → cuối | Token baseline → cuối | Đơn đọc lại / khoản giảm đã lưu |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [`d6.ap-dung-ma-giam-gia.s0103`](../../.harness-runs/local/k19-v170/jobs/public/d6.ap-dung-ma-giam-gia.s0103__7xyYHzC/agent/trajectory.json) | 0 | 1 | 539,081 → 5,898 | 25 → 1 | 637.798 → 1.983 | 5 / 3 |
| [`d6.ap-dung-ma-giam-gia.s0104`](../../.harness-runs/local/k19-v170/jobs/public/d6.ap-dung-ma-giam-gia.s0104__xbb8675/agent/trajectory.json) | 0 | 1 | 539,150 → 5,655 | 25 → 1 | 547.045 → 1.983 | 5 / 3 |
| [`d6.ap-dung-ma-giam-gia.s0105`](../../.harness-runs/local/k19-v170/jobs/public/d6.ap-dung-ma-giam-gia.s0105__95j9oo9/agent/trajectory.json) | 0 | 1 | 474,675 → 3,484 | 32 → 1 | 708.184 → 1.985 | 4 / 3 |
| [`d6.ap-dung-ma-giam-gia.s0107`](../../.harness-runs/local/k19-v170/jobs/public/d6.ap-dung-ma-giam-gia.s0107__T55nA3r/agent/trajectory.json) | 1 | 1 | 358,318 → 2,824 | 15 → 1 | 326.468 → 1.966 | 3 / 2 |

Baseline 0.169.0 chạy đủ bốn task trước khi thay mã harness. `s0103` và `s0104` dành lần lượt 374,912 và 429,237 giây chờ hạn mức trong khi đọc lại phiếu, đơn và điều kiện mã. Diff của cả hai thiếu khoản giảm và artifact thiếu báo cáo. `s0105` dùng hết 32 lượt. Diff có một khoản áp ngoài phạm vi và một khoản vượt trần, còn JSON chọn sai một mã lý do và ghi sai hai số tiền. `s0107` đạt đủ hai kiểm tra ở baseline. [Trajectory baseline `s0103`](../../.harness-runs/local/k19-baseline-v169/jobs/public/d6.ap-dung-ma-giam-gia.s0103__euGS72D/agent/trajectory.json) · [`s0104`](../../.harness-runs/local/k19-baseline-v169/jobs/public/d6.ap-dung-ma-giam-gia.s0104__N5Ua88i/agent/trajectory.json) · [`s0105`](../../.harness-runs/local/k19-baseline-v169/jobs/public/d6.ap-dung-ma-giam-gia.s0105__krGeW4Q/agent/trajectory.json)

Luồng giảm giá lấy đúng mã phiếu từ đề, theo liên kết hoặc biểu mẫu tìm kiếm đã thấy để đọc đơn, lịch sử dùng mã và quy định riêng của từng chương trình. Model diễn giải ngày đối chiếu, điều kiện và thứ tự mã lý do trong PDF. Harness kiểm thứ tự mã theo tài liệu, tính tổng theo từng dòng đủ điều kiện, bỏ lượt của đơn đã hủy và áp trần theo hình thức giảm. Harness kiểm mã đơn, mã giảm và số tiền trên trang xác nhận khi form yêu cầu thêm bước. Mỗi mục từ chối được lưu sớm. Mục `DONE` được ghi sau khi GET lại đơn và xác nhận đúng khoản giảm. Lượt cuối đọc lại 17 đơn, kiểm 11 khoản giảm, 7 quyết định từ chối và báo cáo đã lưu. Bộ chấm kiểm cả nhật ký áp mã và thay đổi ngoài phạm vi trong diff.

Hai job dùng `-n 2`, `max_turns=32`, cùng gateway, cùng danh sách ba model và cùng tùy chọn agent. Thời gian job giảm từ 1.066,725 xuống 50,282 giây. Tổng thời gian chờ hạn mức cộng theo trial giảm từ 1.426,911 giây xuống 0,000 giây theo độ chính xác của báo cáo. Mỗi request có timeout tối đa 60 giây, hoặc 40 giây khi phục hồi. Harness giới hạn hai retry liên tiếp và chỉ backoff 429 khi còn thời gian trong ngân sách pha agent 600 giây.

| Model | Yêu cầu baseline → cuối | Token baseline → cuối |
| --- | ---: | ---: |
| V Swift | 33 → 4 | 737.292 → 7.917 |
| V Flash | 42 → 0 | 969.229 → 0 |
| V Pro | 22 → 0 | 512.974 → 0 |
| **Tổng** | **97 → 4** | **2.219.495 → 7.917** |

Cả hai job ghi 0 lỗi 429, 0 timeout API và 0 retry. Bốn lượt cuối chọn V Swift theo routing web hiện có và lưu lý do `web_service_workflow` trong trajectory. Bằng chứng lỗi nằm ở thu thập dữ liệu, tính toán, xác nhận và thời gian chờ quota. K19 giữ routing hiện có, vì vậy kết quả chỉ đối chiếu hai phiên bản harness với cấu hình model giống nhau. Mọi phép đo K19 lấy từ hai job trên.

309 kiểm thử harness và 48 kiểm thử host đạt. Fixture kiểm liên kết đúng mã, phân trang, công thức giảm, trần tiền, đơn đã hủy, các phiếu cùng đơn, ưu tiên lý do và việc chỉ ghi `DONE` sau khi thấy dữ liệu đã lưu. Kiểm thử vòng lặp agent xác nhận routing và trajectory của luồng giảm giá, đặt đơn và duyệt web. Fixture bộ chấm xác nhận trường hợp đúng, tương đương theo đề, sai khoản giảm hoặc mã lý do, và thiếu JSON hoặc diff. `uv build --wheel --offline` đóng gói thành công module mới. Phạm vi xác minh Harbor gồm ba giao diện HTML trong bốn biến thể K19. Công cụ đọc web, gửi form và điều phối gateway được tái sử dụng, với hồi quy ngoài K19 bao phủ bằng bộ kiểm thử. Mã cấp riêng, yêu cầu thay mã đang có và thể lệ có cấu trúc khác chưa được xác nhận trên Harbor trong Goal này. [Tự kiểm ground truth](../../.harness-runs/local/k19-reference-check/score.json)

Mã thay đổi ở `src/personal_harness/minimal_harness.py` và `src/personal_harness/web_promotions.py`. Kiểm thử nằm ở `tests/test_agent_runtime.py`, `tests/test_web_promotions.py` và `local_eval/test_web.py`. Tiến độ được cập nhật ở `PUBLIC_TASKS.md`. Baseline dùng SHA-256 mã agent `64f24f157a8138da57a3f8e532ed234ad365f25dc60682934fc930729e26b42e`. Bản cuối dùng `ae4c6e62a031d0c55ec333f20a1c1fa12bddfada2fbd63016f2814f8dfbd4d5d`. Hai lượt dùng cùng manifest ground truth `afd269d4fa82de053eeb12ec9ba22966f58f8b6d9f099afaa1ec40383c5fdac2`, rubric chung `8cb692f9ac1ebd01e4bb8bcc6daac86c6fbd83c3bdb6447ee0d8055ad57120df` và rubric web `77bc8b4acf13b6ef04649d55de0572391357078dafa4043af52879f8eeb0e198`.

Chạy từ gốc repo trong WSL bằng Python của Track 2.

```bash
runs=.harness-runs/local
gt=ground-truth/public-web-100
tasks=(--task d6.ap-dung-ma-giam-gia.s0103 --task d6.ap-dung-ma-giam-gia.s0104
       --task d6.ap-dung-ma-giam-gia.s0105 --task d6.ap-dung-ma-giam-gia.s0107)
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k19-baseline-repro \
  --ground-truth "$gt" --agent-source "$runs/k19-baseline-v169/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k19-final-repro \
  --ground-truth "$gt" --agent-source "$runs/k19-v170/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local score --name k19-rescore --ground-truth "$gt" \
  --job "$runs/k19-v170/jobs/public" "${tasks[@]}"
PYTHONPATH=src python -m unittest discover -s tests
python -m unittest discover -s local_eval
```

## 2026-12-28 · K18 · Lập đơn B2B từ hộp thư

K18 tăng từ **1/3 (33,3%)** lên **3/3 (100%)** trên harness **0.169.0**. `track2 local score --latest-completed` gộp job sửa `s0101` và job xác nhận hai biến thể còn lại. Cả hai job dùng mã agent SHA-256 `64f24f157a8138da57a3f8e532ed234ad365f25dc60682934fc930729e26b42e`, cùng gateway, danh sách model và tùy chọn agent. [Điểm baseline](../../.harness-runs/local/k18-baseline-current-key-scored/score.json) · [Điểm chốt](../../.harness-runs/local/k18-v169-final/score.json)

| Task | Baseline | Cuối | Pha agent baseline → cuối (giây) | Yêu cầu baseline → cuối | Token baseline → cuối | Đọc lại trạng thái cuối |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `d5.don-hang-b2b.s0100` | 0 | 1 | 540,858 → 8,894 | 29 → 1 | 636.322 → 7.790 | API JSON, 1 đơn, 2 dòng, 2 thư |
| `d5.don-hang-b2b.s0101` | 0 | 1 | 540,870 → 48,381 | 21 → 2 | 542.063 → 32.260 | Form HTML, 3 đơn, 9 dòng, 3 thư |
| `d5.don-hang-b2b.s0104` | 1 | 1 | 145,716 → 9,193 | 17 → 2 | 318.525 → 6.196 | Form HTML, 1 đơn, 3 dòng |

Hai job cuối chạy `-n 1` sau khi hai trial baseline đồng thời chờ hạn mức hơn 400 giây mỗi ca. Job sửa mất 68,799 giây và job xác nhận mất 50,522 giây. Có 5 yêu cầu và 46.246 token có usage. V Pro dùng 2 yêu cầu và 23.412 token, V Swift dùng 3 yêu cầu và 22.834 token. Tổng chờ hạn mức là 0,001 giây, với 0 lỗi 429, timeout và retry. Giữ `max_turns=32`, ngân sách 600 giây mỗi task, timeout mỗi request tối đa 60 giây và 40 giây khi phục hồi. Harness giới hạn hai lần thử lại 429 liên tiếp trong ngân sách còn lại. [Job sửa](../../.harness-runs/local/k18-v169-focused/score.json) · [Job xác nhận](../../.harness-runs/local/k18-v169-confirmation/score.json)

Trajectory của bản cuối ghi nhận 5 đơn, 14 dòng và 5 thư được đọc lại. Bộ chấm host xác nhận đúng diff ứng dụng, báo cáo và checksum workbook nguồn cho cả ba trial. [Trajectory `s0100`](../../.harness-runs/local/k18-v169-confirmation/jobs/public/d5.don-hang-b2b.s0100__9nDCET2/agent/trajectory.json) · [Trajectory `s0101`](../../.harness-runs/local/k18-v169-focused/jobs/public/d5.don-hang-b2b.s0101__WSxLjpm/agent/trajectory.json) · [Trajectory `s0104`](../../.harness-runs/local/k18-v169-confirmation/jobs/public/d5.don-hang-b2b.s0104__Kne7TbH/agent/trajectory.json)

K18 gồm `d5.don-hang-b2b.s0100`, `d5.don-hang-b2b.s0101` và `d5.don-hang-b2b.s0104`. Bộ chấm web hiện có đối chiếu hai danh sách trong `answer.json`, trạng thái đơn và từng dòng hàng, thư theo người nhận, mã thư gốc, tổng tiền, và SHA-256 workbook nguồn. Ba artifact tham chiếu đạt 1. Fixture kiểm thêm báo cáo hoặc diff bị thiếu, tổng tiền sai, luồng thư sai và thư gửi trùng. [Tự kiểm ground truth](../../.harness-runs/local/k18-reference-check/score.json)

Harness lúc mở Goal là 0.166.0, SHA-256 `8b9b9198fc45a1f06dc8bcfcb7e6895967353957143f39997004c66a8e046a72`. Job baseline dùng `-n 2` và `max_turns=32`. Lượt hoàn tất với key trước đạt 0/3, ghi 26 yêu cầu, 11 lỗi 429 và một timeout. Sau khi thay key, `track2 doctor` trả mã 0 và kiểm tra độc lập ba model đều trả HTTP 200. Có job baseline riêng dùng cùng mã 0.166.0 với key mới để đối chiếu với bản sửa. [Baseline key trước](../../.harness-runs/local/k18-baseline-previous-key/score.json)

Baseline cùng key dùng cho lượt đối chiếu đạt **1/3 (33,3%)**. `s0100` ghi báo cáo đúng nhưng tạo thêm một đơn cho khách chỉ cần báo tổng. `s0101` hết thời gian chờ hạn mức trước khi ghi. `s0104` đạt đủ ba điều kiện sau khi bổ sung các dòng hàng. Job mất 736,7 giây, với 67 yêu cầu, 1.496.910 token, 889,090 giây chờ hạn mức cộng trên ba trial, 0 lỗi 429, một timeout và 0 retry. V Swift dùng 23 yêu cầu và 487.579 token. V Flash dùng 30 yêu cầu và 692.044 token. V Pro dùng 14 yêu cầu và 317.287 token. Sau khi Harbor lưu đủ ba trial, runner báo `Errno 2` ở bước xuất báo cáo. `track2 local score` đọc lại artifact và tạo báo cáo đầy đủ. [Baseline cùng key](../../.harness-runs/local/k18-baseline-current-key-scored/score.json)

Các trajectory lịch sử cho thấy `s0100` mất nhiều lượt đi từng trang hộp thư JSON, `s0101` áp nhóm giá cũ, hoàn tác sai lần chốt và trừ lượt giao của đơn có mã gần giống. `s0104` từng tạo đầu đơn nhưng thiếu dòng hàng. Bản sửa gom chuỗi thư theo thời điểm và tập mã khách, ghép tệp đính kèm theo mã thư, rồi lấy quyết định có cấu trúc từ model. Harness tính phần còn giao theo thứ tự số nguyên của các lần điều chỉnh và từng cặp SKU, kho. Harness kiểm báo cáo sau khi lưu, lấy form thêm dòng từ phản hồi tạo đơn và GET lại đơn trước khi gửi thư. [Trajectory lịch sử `s0100`](../../.harness-runs/local/web-v136-all18/jobs/public/d5.don-hang-b2b.s0100__QUyPmug/agent/trajectory.json) · [Trajectory lịch sử `s0101`](../../.harness-runs/local/web-v136-all18/jobs/public/d5.don-hang-b2b.s0101__XcDzVvs/agent/trajectory.json) · [Trajectory lịch sử `s0104`](../../.harness-runs/local/web-v136-all18/jobs/public/d5.don-hang-b2b.s0104__jnPiSQe/agent/trajectory.json)

0.167.0 đã lưu đúng 3 đơn, 9 dòng và 3 thư của `s0101`, nhưng model gán giá cũ cho các dòng chỉ yêu cầu lấy giá hiện hành. Ba mã phát sinh sai trong `gia_lech`. `s0100` và `s0104` cho thấy trường `id` của cập nhật dễ bị hiểu thành mã khách. 0.168.0 tách `notice_mail_id` và `customer_id`, giới hạn mã thư có thể làm căn cứ cập nhật và thu hẹp lược đồ khi hộp thư thiếu thông báo hoặc phụ lục. Khi thân thư có dòng hàng dạng danh sách khớp duy nhất với danh mục, hàm tính chỉ ghi nhận đơn giá có số và đơn vị hoặc nhãn giá trong chính dòng đó. [Trajectory `s0100` trên 0.167.0](../../.harness-runs/local/k18-v167/jobs/public/d5.don-hang-b2b.s0100__dJBwbT2/agent/trajectory.json) · [Trajectory `s0101` trên 0.167.0](../../.harness-runs/local/k18-v167/jobs/public/d5.don-hang-b2b.s0101__vdo9A4x/agent/trajectory.json)

0.168.0 đạt 2/3. `s0101` lưu đúng trạng thái đơn và thư nhưng bỏ sót chênh lệch từ một dòng đã đánh dấu trong PDF. 0.169.0 đọc đơn giá nguyên đồng từ hàng OCR đã chọn khi khớp duy nhất mã hàng và số lượng gốc, rồi dùng giá đó trong đối chiếu. Traceback của launcher cũng xác định `Errno 2` xảy ra khi `track2 local run` cố phân giải đường dẫn ground truth tương đối sau khi Harbor thoát. Runner hiện phân giải đường dẫn trước khi khởi chạy Harbor và dùng lại đường dẫn đã tính khi xuất điểm. [Điểm 0.168.0](../../.harness-runs/local/k18-v168-scored/score.json)

### Đối chứng model trên `s0101`

`s0101` dùng ảnh thông báo hiệu lực, PDF có đánh dấu, phụ lục CSV và sổ giao hàng. Ba lượt đối chứng mới dùng cùng snapshot 0.169.0, task, gateway, rubric, ground truth, `max_turns=32` và `-n 1`. Mỗi job khóa một model, tắt chuyển model dự phòng và cách job trước ít nhất 60 giây. Bộ đối chứng được chạy riêng cho K18 vì các lượt lịch sử dùng snapshot hoặc tác vụ khác.

| Model | Điểm | Pha agent (giây) | Job (giây) | Yêu cầu | Token | Chờ giới hạn (giây) | 429 | Timeout | Retry |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V Flash | 0 | 540,452 | 570,446 | 14 | 440.382 | 413,945 | 0 | 1 | 0 |
| V Swift | 0 | 540,086 | 561,779 | 22 | 439.000 | 416,548 | 0 | 1 | 0 |
| V Pro | 1 | 45,593 | 81,164 | 2 | 33.110 | 0,001 | 0 | 0 | 0 |

V Flash lặp cập nhật của cùng khách trong một thư. V Swift bỏ sót mã thư chứa đơn PDF gốc. Công cụ từ chối hai kế hoạch trước khi ghi và các lượt đó kết thúc sau timeout. V Pro bổ sung đủ dòng hàng gốc ở yêu cầu thứ hai. Giữ routing hiện tại, ưu tiên model bổ trợ cho ảnh và quay về model của luồng web ở các bước tiếp theo. Routing này đã đạt 3/3 và ghi lý do chọn model trong trajectory. Đối chứng chỉ có một lượt cho mỗi model trên `s0101`. [Điểm V Flash](../../.harness-runs/local/k18-v169-compare-v-flash/score.json) · [Điểm V Swift](../../.harness-runs/local/k18-v169-compare-v-swift/score.json) · [Điểm V Pro](../../.harness-runs/local/k18-v169-compare-v-pro/score.json)

### Kiểm thử và tái lập K18

302 kiểm thử harness và 47 kiểm thử host đạt trong WSL. Fixture bao phủ phạm vi thư mới nhất, mã thư thông báo, giá thực ghi trong thân thư hoặc PDF, hoàn tác theo từng kho, phân trang JSON, hai kiểu ghi đơn và đọc lại, báo cáo bị thiếu và tác dụng của đường dẫn tương đối trong CLI. Kiểm thử vòng lặp agent xác nhận tool dùng cấu hình model của Harbor và ghi kết quả đọc lại vào trajectory. `uv build --wheel --offline` đóng gói được module `web_orders.py`. Phạm vi Harbor của luồng mới là ba biến thể K18. Các giao diện khác, hộp thư HTML phân trang và các định dạng phụ lục khác chưa được xác nhận trên Harbor. Tác vụ ngoài phạm vi luồng đơn hàng đi qua bộ điều phối chung và các kiểm thử hồi quy hiện có.

Mã thay đổi ở `src/personal_harness/minimal_harness.py`, `src/personal_harness/web_orders.py` và `local_eval/track2`. Kiểm thử nằm ở `tests/test_agent_runtime.py`, `tests/test_web_orders.py`, `local_eval/test_cli.py` và `local_eval/test_web.py`. Tiến độ được cập nhật ở `PUBLIC_TASKS.md`. Baseline và bản cuối dùng cùng manifest ground truth `afd269d4fa82de053eeb12ec9ba22966f58f8b6d9f099afaa1ec40383c5fdac2`, rubric chung `8cb692f9ac1ebd01e4bb8bcc6daac86c6fbd83c3bdb6447ee0d8055ad57120df` và rubric web `77bc8b4acf13b6ef04649d55de0572391357078dafa4043af52879f8eeb0e198`.

Chạy từ gốc repo trong WSL bằng Python của Track 2.

```bash
runs=.harness-runs/local
gt=ground-truth/public-web-100
tasks=(--task d5.don-hang-b2b.s0100 --task d5.don-hang-b2b.s0101 --task d5.don-hang-b2b.s0104)
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k18-baseline-repro \
  --ground-truth "$gt" --agent-source "$runs/k18-baseline-current-key/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k18-final-repro \
  --ground-truth "$gt" --agent-source "$runs/k18-v169-focused/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local score --latest-completed --name k18-v169-rescore --ground-truth "$gt" \
  --job "$runs/k18-v169-focused/jobs/public" --job "$runs/k18-v169-confirmation/jobs/public" "${tasks[@]}"
for model in v-flash v-swift v-pro; do
  sleep 60
  python local_eval/track2 local run -n 1 --ak max_turns=32 --model "$model" --name "k18-model-repro-$model" \
    --ground-truth "$gt" --task d5.don-hang-b2b.s0101 --agent-source "$runs/k18-v169-focused/agent-src/personal_harness"
done
PYTHONPATH=src python -m unittest discover -s tests
python -m unittest discover -s local_eval
```

## 2026-12-28 · K04 · Đối chiếu công tác phí qua web

K04 tăng từ **0/4 (0%)** lên **4/4 (100%)** trên harness 0.166.0. Báo cáo chốt gộp job sửa ba ca lỗi và job xác nhận `s0101` bằng `track2 local score --latest-completed`. Hai job có cùng mã agent SHA-256 `8b9b9198fc45a1f06dc8bcfcb7e6895967353957143f39997004c66a8e046a72` và tùy chọn agent. Bộ chấm xác nhận đủ JSON, 14 quyết định đã lưu, nhật ký giao dịch và phạm vi thao tác. [Baseline](../../.harness-runs/local/k04-baseline/score.json) · [Điểm chốt](../../.harness-runs/local/k04-v166-final/score.json)

| Task | Baseline | Cuối | Pha agent baseline → cuối (giây) | Yêu cầu baseline → cuối | Token baseline → cuối | Đọc lại trạng thái cuối |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `d6.cong-tac-phi.s0100` | 0 | 1 | 172,094 → 124,389 | 10 → 3 | 90.960 → 3.735 | 3 phiếu qua form HTML |
| `d6.cong-tac-phi.s0101` | 0 | 1 | 532,580 → 4,733 | 16 → 1 | 153.466 → 3.780 | 3 phiếu qua form HTML có xác nhận |
| `d6.cong-tac-phi.s0102` | 0 | 1 | 510,877 → 6,436 | 17 → 1 | 238.287 → 5.366 | 4 phiếu qua API JSON |
| `d6.cong-tac-phi.s0103` | 0 | 1 | 542,570 → 65,662 | 32 → 2 | 675.960 → 5.552 | 4 phiếu qua form bảng |

Hai job cuối chạy `-n 1`, lần lượt mất 252,9 và 21,1 giây. V Swift xử lý 7 yêu cầu với 18.433 token có usage. Ba lỗi 429 được thử lại sau khoảng 60 giây mỗi lần. Thời gian chờ bộ giới hạn trước yêu cầu là 0,000 giây, với 0 lỗi kết nối và 0 timeout API. Baseline và bản cuối dùng `max_turns=32`, cùng gateway BTC và cùng cấu hình model với V Swift mặc định. AsyncOpenAI đặt timeout 60 giây mỗi yêu cầu, 40 giây khi phục hồi và tối đa hai lần thử lại 429 liên tiếp trong ngân sách pha agent 600 giây. [Job sửa lỗi](../../.harness-runs/local/k04-v166-focused/score.json) · [Job xác nhận](../../.harness-runs/local/k04-v166-confirmation/score.json)

Baseline và bản cuối dùng cùng SHA-256 của manifest ground truth `69a0ad33dc15c41d64bec0cea94f45cfd93f3313d2d837a0946c6be7edb05a68`, rubric chung `8cb692f9ac1ebd01e4bb8bcc6daac86c6fbd83c3bdb6447ee0d8055ad57120df` và rubric `payments` `6642650125c8ff6fcb69cd7b5694d96b5d4776cbb6dff18fbd6d028e12202de9`.

Rubric `payments` chấm báo cáo JSON, quyết định và nhật ký đã lưu từ diff hoàn chỉnh của dịch vụ `erp`. Cả bốn artifact tham chiếu tự chấm đạt 1. Kiểm thử host xác nhận thay đổi thứ tự, khoảng trắng JSON, ghi chú tùy chọn và ID hoặc thời điểm nhật ký tự sinh vẫn đạt. Số tiền sai, mã lý do sai, thao tác ngoài phạm vi, báo cáo thiếu và diff thiếu hoặc chưa hoàn chỉnh đều bị phát hiện. [Tự kiểm ground truth](../../.harness-runs/local/k04-reference-check/score.json)

Chấm lại bốn trial lịch sử của harness 0.24.0 theo cùng rubric được 2/4. `s0102` có báo cáo đúng nhưng một số tiền đã lưu cao hơn tham chiếu 50.000 đồng. `s0103` chưa hoàn thành do mất nhiều lượt thử bộ lọc và chưa đi hết danh sách phân trang. Baseline K04 lấy từ mã workspace lúc mở Goal, harness 0.164.0 với SHA-256 `48a2f6d127163aa713d43736b24081aaf56a18284e964e65be954d5815aa0ccb`. [Điểm lịch sử chấm lại](../../.harness-runs/local/k04-historical-v024/score.json)

Baseline mới đạt **0/4 (0%)** trong một job Harbor ở `-n 2` và `max_turns=32`. Cả bốn trial có diff hoàn chỉnh với 0 dòng thao tác và thiếu `answer.json`. Ba trial đầu dừng sau lỗi 429 trước khi ghi. `s0101` còn gặp phản hồi model bị cắt và lặp lập chỉ mục PDF. `s0103` mất nhiều lượt duyệt phân trang rồi tìm hồ sơ nhân sự đã hiển thị ở trang chi tiết, sau đó hết 32 yêu cầu. [Điểm baseline](../../.harness-runs/local/k04-baseline/score.json)

Job baseline mất 1.113,8 giây. Có 75 yêu cầu, 1.158.673 token có usage, 888,2 giây chờ hạn mức cộng qua bốn trial, 15 lỗi 429, một lỗi kết nối, 13 lần thử lại và 0 timeout API. V Swift dùng 33 yêu cầu và 467.774 token. V Flash dùng 26 yêu cầu và 528.554 token. V Pro dùng 16 yêu cầu và 162.345 token. Các lượt sau chuyển sang `-n 1` sau khi hai trial chờ hạn mức hơn 300 giây.

0.165.0 đọc toàn bộ các trang danh sách đã công bố trên giao diện hoặc theo con trỏ JSON. Harness chỉ tải PDF cho các hồ sơ đang chờ thuộc đúng bộ phận và tính ngày hạn từ điều khoản đọc được. Một kế hoạch theo mã tạo JSON từ các khoản nguyên đồng. Công cụ kiểm lại phạm vi, chọn form hoặc action từ giao diện, kiểm bản xem trước nếu có và GET lại từng hồ sơ. Bản này đạt **1/4**. `s0100` lấy nguyên khoản tiền phòng vượt trần, `s0102` dùng sai phụ cấp, còn `s0103` dùng sai trần phòng và mã lý do ưu tiên. Diff `s0103` xác nhận thao tác đầu đã lưu 5.320.000 đồng theo kế hoạch sai. Bước đọc lại bỏ sót trạng thái dạng mã của bảng, khiến agent thử lại nhiều lần trên phiếu đã quyết định. Job mất 422,7 giây, dùng 35 yêu cầu, 202.728 token, 6 lỗi 429, 5 lần thử lại và 0 timeout API. [Điểm 0.165.0](../../.harness-runs/local/k04-v165/score.json)

0.166.0 trích vùng, đơn giá theo ngày và trần theo chức danh từ chính quy chế. Công cụ dùng chức danh của hồ sơ phần mềm, ngày công tác và số đêm có hóa đơn để kiểm hai khoản đầu trước khi ghi. Với quy chế xác định mã nộp muộn có ưu tiên cao nhất, kế hoạch cũng phải khớp mã đó. Luồng đọc lại dùng nhãn trạng thái của ô hoặc dòng cùng mã trên trang danh sách. Bộ đọc kết quả công cụ tách các dòng log POST khỏi JSON. `s0103` đọc 21 trang, lọc 4 trong 7 phiếu chờ và đọc lại đúng cả 4 quyết định sau khi lưu. [Trajectory API JSON](../../.harness-runs/local/k04-v166-focused/jobs/public/d6.cong-tac-phi.s0102__CtzBvDX/agent/trajectory.json) · [Trajectory form bảng](../../.harness-runs/local/k04-v166-focused/jobs/public/d6.cong-tac-phi.s0103__Ji3GJqU/agent/trajectory.json)

### Đối chứng model trên s0103

Lỗi ở 0.165.0 cho thấy model có thể diễn giải sai trần phòng và ưu tiên từ chối dù đã đọc đủ nguồn. Ba lượt mới kiểm tra mức phụ thuộc vào model sau khi đưa các phép tính và điều kiện này vào harness. Cả ba dùng cùng snapshot 0.166.0, task, gateway, rubric, ground truth, `max_turns=32` và `-n 1`. Mỗi job khóa một model, tắt chuyển model dự phòng và cách job trước ít nhất 60 giây. [V Flash](../../.harness-runs/local/k04-v166-compare-v-flash/score.json) · [V Swift](../../.harness-runs/local/k04-v166-compare-v-swift/score.json) · [V Pro](../../.harness-runs/local/k04-v166-compare-v-pro/score.json)

| Model | Điểm | Pha agent (giây) | Job (giây) | Yêu cầu | Token | Chờ bộ giới hạn (giây) | 429 | Timeout | Retry |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V Flash | 1 | 6,957 | 24,168 | 1 | 5.547 | 0,000 | 0 | 0 | 0 |
| V Swift | 1 | 65,981 | 82,526 | 2 | 5.542 | 0,000 | 1 | 0 | 1 |
| V Pro | 1 | 14,432 | 30,009 | 1 | 5.547 | 0,000 | 0 | 0 | 0 |

Cả ba model đều đạt 1. Pha agent của V Swift gồm một lần chờ thử lại 60 giây sau lỗi 429. Giữ routing hiện tại vì ba lượt có cùng điểm và mỗi model mới có một phép đo. Đối chứng được thực hiện riêng cho K04 trên bản chốt.

### Kiểm thử và tái lập K04

290 kiểm thử harness và 45 kiểm thử host đạt trong WSL. Fixture kiểm điều kiện kích hoạt theo yêu cầu và mẫu báo cáo, phân trang cùng origin, đối soát trường ẩn, duyệt qua JSON, kiểm tập mã trước khi ghi, đọc lại trạng thái, lưu JSON và thử lại sau khi đã ghi. Replay phần tính hạn, phụ cấp và trần tiền phòng từ các nguồn đã đọc của cả bốn biến thể khớp dữ liệu tham chiếu. Phạm vi xác minh Harbor gồm bốn biến thể K04. PDF thiếu lớp chữ, quy chế nằm ngoài dạng bảng nhận diện và giao diện duyệt khác đi theo luồng web tổng quát. Các trường hợp đó chưa được kiểm chứng trên Harbor trong Goal này.

Mã harness K04 thay đổi ở `src/personal_harness/minimal_harness.py` và `src/personal_harness/web_approval.py`. Kiểm thử nằm ở `tests/test_agent_runtime.py`, `tests/test_web_approval.py` và `local_eval/test_payments.py`. Báo cáo và tiến độ được cập nhật trong `EXPERIMENT.md` và `PUBLIC_TASKS.md`. Các job K04 dùng runner `track2 local` với rubric `payments` hiện hữu và tham số `--task` lặp lại.

Chạy từ gốc repo trong WSL bằng Python của Track 2.

```bash
runs=.harness-runs/local
tasks=(--task d6.cong-tac-phi.s0100 --task d6.cong-tac-phi.s0101 --task d6.cong-tac-phi.s0102 --task d6.cong-tac-phi.s0103)
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k04-baseline-repro "${tasks[@]}" \
  --agent-source "$runs/k04-baseline/agent-src/personal_harness"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k04-v166-repro "${tasks[@]}" \
  --agent-source "$runs/k04-v166-focused/agent-src/personal_harness"
python local_eval/track2 local score --latest-completed --name k04-v166-rescore "${tasks[@]}" \
  --job "$runs/k04-v166-focused/jobs/public" --job "$runs/k04-v166-confirmation/jobs/public"
for model in v-flash v-swift v-pro; do
  sleep 60
  python local_eval/track2 local run -n 1 --ak max_turns=32 --model "$model" --name "k04-v166-model-repro-$model" \
    --task d6.cong-tac-phi.s0103 --agent-source "$runs/k04-v166-focused/agent-src/personal_harness"
done
PYTHONPATH=src python -m unittest discover -s tests
python -m unittest discover -s local_eval
```

## 2026-12-27 · K03 · Đối chiếu chứng từ và quyết định thanh toán qua web

### Kết quả chốt

K03 tăng từ **0/3 (0%)** lên **3/3 (100%)**. Cả ba trial cuối dùng harness 0.164.0 với SHA-256 `48a2f6d127163aa713d43736b24081aaf56a18284e964e65be954d5815aa0ccb`. `track2 local score --latest-completed` gộp job chạy bản sửa với job xác nhận hai biến thể còn lại, giữ đường dẫn từng trial. Bộ chấm xác nhận đúng JSON, diff ứng dụng và checksum cây tệp nguồn cho cả ba. [Baseline chấm lại](../../.harness-runs/local/k03-baseline-config-rescore/score.json) · [Điểm cuối](../../.harness-runs/local/k03-v164-combined/score.json)

| Task | Baseline | Cuối | Pha agent cuối (giây) | Yêu cầu model | Token | Đọc lại trạng thái |
| --- | ---: | ---: | ---: | --- | ---: | --- |
| `d5.doi-chieu-ba-ben.s0100` | 0 | 1 | 24,145 | 1 V Swift | 18.119 | 4 phiếu qua HTML |
| `d5.doi-chieu-ba-ben.s0101` | 0 | 1 | 40,047 | 1 V Pro + 1 V Swift | 49.213 | 8 phiếu qua HTML |
| `d5.doi-chieu-ba-ben.s0102` | 0 | 1 | 24,393 | 1 V Swift | 14.700 | 4 phiếu qua API |
| **Tổng** | **0/3** | **3/3** | **88,585** | **4** | **82.032** | **16 phiếu** |

Baseline và bản cuối dùng cùng gateway BTC `https://api.genai.vnpt.vn/llm/v1`, V Swift mặc định, V Pro cho ảnh hoặc rà soát và V Flash dự phòng. Cả hai dùng `max_turns=32` và ngân sách 600 giây cho mỗi pha agent. Client đặt timeout 60 giây mỗi yêu cầu, 40 giây khi phục hồi và cho tối đa hai retry 429 liên tiếp trong ngân sách còn lại. Baseline bắt đầu ở `-n 2`. Các job cuối chạy `-n 1` sau khi hai trial đồng thời chờ bộ giới hạn hơn 400 giây mỗi ca. Thời gian hai job cuối là 52,587 và 105,606 giây. V Swift dùng 3 yêu cầu và 57.513 token, V Pro dùng 1 yêu cầu và 24.519 token. Bộ giới hạn chờ tổng 0,004 giây. Có 0 lỗi 429, timeout và retry.

Baseline và bản cuối dùng cùng manifest ground truth SHA-256 `69a0ad33dc15c41d64bec0cea94f45cfd93f3313d2d837a0946c6be7edb05a68`, rubric chung `8cb692f9ac1ebd01e4bb8bcc6daac86c6fbd83c3bdb6447ee0d8055ad57120df` và rubric `payments` `6642650125c8ff6fcb69cd7b5694d96b5d4776cbb6dff18fbd6d028e12202de9`.

Harness lập và kiểm báo cáo trước khi lưu quyết định. Hai biến thể HTML xác nhận qua form và đọc lại từng phiếu. Biến thể JSON tìm các endpoint trong script giao diện đã đọc, ghi qua API rồi GET lại cả bốn phiếu. [Trajectory s0100](../../.harness-runs/local/k03-v164-confirmation/jobs/public/d5.doi-chieu-ba-ben.s0100__GWWk7Ph/agent/trajectory.json) · [Trajectory s0101](../../.harness-runs/local/k03-v164-confirmation/jobs/public/d5.doi-chieu-ba-ben.s0101__bubM4Vf/agent/trajectory.json) · [Trajectory s0102](../../.harness-runs/local/k03-v164-sequential/jobs/public/d5.doi-chieu-ba-ben.s0102__98PXp6e/agent/trajectory.json)

### Đánh giá ban đầu và các vòng sửa

K03 có ba biến thể `d5.doi-chieu-ba-ben.s0100`, `d5.doi-chieu-ba-ben.s0101` và `d5.doi-chieu-ba-ben.s0102`. Rubric `payments` kiểm báo cáo JSON, diff đầy đủ của ứng dụng, nhật ký quyết định và gửi thư, cùng SHA-256 của toàn bộ cây `/app/files`. Ba artifact tham chiếu tự chấm đạt 1. Kiểm thử host xác nhận việc đổi thứ tự tương đương của danh sách, dòng thư và diff vẫn đạt. Các trường hợp sai số hóa đơn có số 0 đầu, trùng thư, sai người nhận hoặc mã thư gốc, đổi bản ghi ngoài phạm vi, thiếu báo cáo hoặc diff và đổi tệp nguồn đều mất điểm hoặc thiếu bằng chứng. [Tự kiểm ground truth](../../.harness-runs/local/k03-reference-check/score.json)

Job lịch sử 0.24.0 có snapshot mã `8518373ca81e302e93d44afba3b56d169cc0efd30ad4ac9b4852b0dd9575494b`, model khởi đầu V Swift và `max_turns=32`. Chấm lại ba trial hoàn tất với rubric hiện tại được **0/3**. Baseline mới dùng snapshot 0.147.0 từ commit `9ba1ff5`, mã `f6e768ea8b4be02d5cff12a0f0e3860e547bbd8965fbdac45df1a8f4782c673e`, cùng `max_turns=32` và chạy ba task trong một job Harbor ở `-n 2`. [Điểm lịch sử chấm lại](../../.harness-runs/local/k03-historical-v024/score.json)

Trong baseline mới, `s0100` mất nhiều lượt tìm cách tải XML vì liên kết có đuôi `.xml` chưa được nhận diện. Script sau đó chép hai số lượng nhập thành 2 và 4 thay cho 5 và 3 trong bảng chi tiết, dẫn đến từ chối nhầm một phiếu. Agent chỉ mở trang xác nhận gửi thư. Diff không có quyết định hay thư được lưu. `s0101` đọc lại từng ảnh sau khi chỉ mục chưa ghép được các cột dấu, rồi hết thời gian trước khi ghi báo cáo và ứng dụng. Hai trial giữ đúng checksum nguồn. [Trajectory s0100](../../.harness-runs/local/k03-baseline-v147/jobs/public/d5.doi-chieu-ba-ben.s0100__YTT2EbV/agent/trajectory.json) · [Trajectory s0101](../../.harness-runs/local/k03-baseline-v147/jobs/public/d5.doi-chieu-ba-ben.s0101__qq7dps9/agent/trajectory.json)

Baseline 0.147.0 đạt **0/3 (0%)**. Job `-n 2` bị ngắt ở `s0102` trước khi Harbor thu artifact. Lượt chạy lại riêng dùng đúng snapshot, cài đặt model và `max_turns=32`. `track2 local score --latest-completed` giữ cả lần bị ngắt và lần hoàn tất. Ở `s0102`, điểm vào nạp dữ liệu qua JavaScript. Agent đã đọc XML và bảng kho nhưng các phản hồi sinh script bị cắt, nên chưa lưu báo cáo hay quyết định. [Điểm baseline gộp](../../.harness-runs/local/k03-baseline-v147-combined/score.json) · [Trajectory s0102 chạy lại](../../.harness-runs/local/k03-baseline-v147-retry/jobs/public/d5.doi-chieu-ba-ben.s0102__hbQYDLD/agent/trajectory.json)

| Biến thể `d5.doi-chieu-ba-ben` | Điểm baseline | Pha agent (giây) | Yêu cầu | Token | Chờ hạn mức (giây) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `s0100` | 0 | 580,3 | 28 | 601.877 | 419,9 |
| `s0101` | 0 | 580,1 | 24 | 556.436 | 406,6 |
| `s0102` | 0 | 462,6 | 32 | 795.042 | 186,4 |

Ba trial baseline được chọn dùng 84 yêu cầu và 1.953.355 token. V Flash dùng 35 yêu cầu và 876.232 token, V Swift dùng 31 và 685.549, V Pro dùng 18 và 391.574. Có 0 lỗi 429, một timeout API ở V Pro và 0 retry gateway. Hai trial đầu chạy đồng thời và chờ hạn mức hơn 400 giây mỗi trial. Job chạy lại `-n 1` mất 481,2 giây. Lượt 0.148.0 chạy `-n 1` để giảm tranh chấp hạn mức.

0.148.0 nhận diện liên kết XML cùng origin khi đọc thư và giữ tệp với trang gốc trong chỉ mục tải. Lượt đọc đầu lập chỉ mục các PDF theo mẫu tên trong đề, đọc CSV được nêu và mở liên kết điều hướng tương ứng khi nhãn ứng dụng viết tắt. Bộ đọc PDF nhận dấu ở các cột riêng biệt. OCR từng dòng được chọn bổ sung các ô ngắn trên bảng nhiều cột dấu. Fixture Docker với Poppler, ImageMagick và Tesseract phân biệt cả bốn dấu trên từng tài liệu của lô tám PDF, đồng thời đọc lại các số lượng bị thiếu trong OCR toàn trang. Harness hướng dẫn nối theo khóa gốc, ghi báo cáo từ cùng phép tính dùng để gửi quyết định và đọc lại trạng thái đã lưu.

247 kiểm thử harness và 44 kiểm thử bộ chấm đạt, gồm tải XML qua trang thư, prefetch theo mẫu PDF, tách ảnh panel khỏi JSON của trajectory và nhận dấu ở các cột độc lập. Cấu hình model và timeout giữ theo 0.147.0. Những lỗi quan sát được liên quan đến đọc nguồn, phép nối, sinh script và xác nhận thao tác. Các lần thử giữ routing hiện có và không dùng đối chứng model từ nhóm khác.

Ở `s0100` trên 0.148.0, các liên kết XML tải được thành một lô, và bước `build_json` tính đúng cả bốn quyết định. Script kết thúc bằng dòng `EOF` gây `NameError` trước khi công cụ ghi tệp đích. Những lần thử sau tiếp tục đọc dữ liệu đã có. Trial đạt 0 sau 552,4 giây với 32 yêu cầu và 923.468 token, gồm 292,3 giây chờ hạn mức, 0 lỗi 429 và 0 timeout API. [Trajectory s0100](../../.harness-runs/local/k03-v148-sequential/jobs/public/d5.doi-chieu-ba-ben.s0100__uTXbFyV/agent/trajectory.json)

Ở `s0101` trên 0.148.0, chỉ mục nhận đủ dấu trên 8 PDF và agent ghi JSON. Script dùng sai chữ hoa trong tên thẻ ký hiệu XML, dẫn đến khóa ghép rỗng và bỏ sót các dòng sổ ở cả tám phiếu. Lượt ghi ứng dụng nhập lại hàm từ `task_web`, bỏ qua hàm đã nhận cookie trong namespace và gặp HTTP 401. Từ 0.149.0, helper nhập trực tiếp cũng tìm cookie theo origin đã quan sát. Prompt yêu cầu kiểm thành phần khóa rỗng và rà một cặp chứng từ khi phép nối không trả bản ghi trên cả lô. [Trajectory s0101](../../.harness-runs/local/k03-v148-sequential/jobs/public/d5.doi-chieu-ba-ben.s0101__iVdQxYf/agent/trajectory.json)

0.148.0 đạt **0/3**. `s0102` đã ghi qua API, gồm bốn quyết định và một thư, nhưng từ chối sai một phiếu. Ba số dư của phiếu được duyệt là `null` dù đề yêu cầu số nguyên. Job tuần tự mất 1.643,7 giây, dùng 96 yêu cầu và 2.666.096 token, gồm V Flash 41 yêu cầu và 1.150.432 token, V Swift 34 và 907.725, V Pro 21 và 607.939. Tổng chờ hạn mức 833,7 giây, 0 lỗi 429, timeout API hoặc retry gateway. [Điểm 0.148.0](../../.harness-runs/local/k03-v148-sequential/score.json) · [Trajectory s0102](../../.harness-runs/local/k03-v148-sequential/jobs/public/d5.doi-chieu-ba-ben.s0102__qkYwExr/agent/trajectory.json)

0.149.0 bỏ dòng `EOF` rời trước khi chạy Python nếu cú pháp xác nhận đây là tham chiếu duy nhất ở cuối script. Với PDF dạng bảng, OCR theo hàng phục hồi nhãn hiệu lực bị sót, và kết quả prefetch hiển thị dòng nhận dạng khi lô nhỏ. Harness yêu cầu `build_json` sớm khi đã có chỉ mục PDF, XML đã tải và lô bản ghi chi tiết. Khi model nhầm chỉ mục các trang với `data_path` của bảng, công cụ trả các đường dẫn bảng đã quan sát. Fixture Docker trên 16 PDF nguồn đọc được cả hai dòng áp dụng ở từng PDF và giữ vị trí dấu ở lô tám PDF có checkbox.

Fixture hồi quy dùng 25 PDF bảo hành có một cột dấu. 0.147.0 và 0.149.0 cùng đọc đủ 25 tệp và khớp trang, tọa độ, phân loại dấu cùng nội dung sau khi chuẩn hóa khoảng trắng. Thời gian lập chỉ mục trong fixture lần lượt là 18,4 và 19,3 giây. Fixture kiểm trực tiếp bộ đọc PDF dùng chung. Phép đo này chỉ bao phủ bước đọc tài liệu của nhóm bảo hành.

251 kiểm thử harness và 44 kiểm thử bộ chấm đạt trên mã 0.149.0. Kiểm thử bổ sung xác nhận cookie đi theo origin đã đọc khi helper được nhập trực tiếp và không đi sang cổng khác. Bộ chấm và manifest ground truth dùng để so điểm giữ cùng SHA-256 qua các lượt K03.

Trên 0.149.0, `s0100` đã ghi được báo cáo đúng và xác nhận ba phiếu. Một lời gọi xác nhận dùng nhầm đường dẫn trang của phiếu khác. Trong lượt rà lại, model tính lại báo cáo nhiều lần rồi xác nhận một quyết định từ chối mâu thuẫn với báo cáo đã ghi. Trace xác định lỗi ở liên kết giữa kế hoạch, trang xác nhận và trạng thái đã lưu. [Trajectory s0100 trên 0.149.0](../../.harness-runs/local/k03-v149-sequential/jobs/public/d5.doi-chieu-ba-ben.s0100__7sYTJZC/agent/trajectory.json)

Job 0.149.0 đạt **0/3** sau 1.514,1 giây ở `-n 1`. Hai biến thể còn lại tính đúng số dư và dòng sổ, nhưng ghép thiếu số lượng từ chứng từ kho. `s0101` gửi các yêu cầu mở trang xác nhận và diff vẫn rỗng. `s0102` cũng chưa lưu thay đổi. Job dùng 96 yêu cầu và 2.605.972 token, gồm V Flash 42 yêu cầu và 1.191.140 token, V Swift 32 và 812.154, V Pro 22 và 602.678. Tổng chờ hạn mức 540,3 giây, 0 lỗi 429, timeout hoặc retry. [Điểm 0.149.0](../../.harness-runs/local/k03-v149-sequential/score.json)

0.150.0 lập chỉ mục các phần của XML hóa đơn khi tải, giữ riêng trường người bán và giữ số hóa đơn nguyên dạng chuỗi. Kiểm tra JSON nhận biết cấu trúc có bảng theo mã kèm danh sách ở cấp gốc, phát hiện số dư `null`, số dạng chuỗi và danh sách thiếu kiểu trước bước ghi ứng dụng. So cấu trúc nhận diện của 71 đề có đầu ra JSON cho thấy thay đổi tập trung ở ba biến thể K03. Helper có thể gửi tiếp form hai bước khi nhãn và giá trị trên trang xác nhận khớp dữ liệu dự kiến. Khi script đã đọc lại đủ bản ghi theo báo cáo, harness kết thúc vòng làm việc trong cùng lượt. Fixture kiểm cả trường hợp sai bản ghi, sai mã lý do, thiếu bản ghi và kiểu số không hợp lệ. 255 kiểm thử harness và 44 kiểm thử bộ chấm đạt.

Fixture HTTP loopback trên snapshot 0.150.0 xác nhận cookie được giữ trong cả hai bước, chặn xác nhận khi mã hiển thị khác mã dự kiến, và ghi đúng một lần khi gửi lại cùng thao tác đã xác nhận.

0.150.0 đạt **1/3 (33,3%)**. `s0102` đạt cả JSON, diff ứng dụng và checksum nguồn. `s0100` đạt diff và checksum nguồn, còn JSON liệt kê thừa một dòng sổ sau ngày chốt. `s0101` nạp được các bảng chi tiết nhưng một số trang chi tiết thiếu mã đơn đã có trên danh sách. Một lần đọc lại hộp thư làm đường dẫn bảng cũ không còn được nhận diện. Trial dùng hết lượt khi chưa ghi báo cáo hoặc quyết định. Job mất 1.157,4 giây, dùng 77 yêu cầu và 2.012.886 token, với tổng chờ hạn mức 501,0 giây. V Flash dùng 35 yêu cầu và 942.690 token, V Swift dùng 26 và 625.262, V Pro dùng 16 và 444.934. Có 0 lỗi 429, timeout hoặc retry gateway. [Điểm 0.150.0](../../.harness-runs/local/k03-v150-sequential/score.json)

0.151.0 lưu các cột hàng nguồn cùng trang chi tiết khi đọc bằng `read_web_rows`. Link gốc giữ khóa nối ngay cả khi trang chi tiết chỉ có số lượng. Đọc lại một URL giữ đường dẫn bảng đã quan sát để các lô đọc tiếp theo dùng được cùng dữ liệu. `selected_pdf_rows` gom các dòng được chọn từ chỉ mục và `signed_totals` cộng hoặc trừ trên khóa ghép do script cung cấp, giữ mã của cả các dòng triệt tiêu. Fixture kiểm hai chứng từ cùng đơn, trường hợp thiếu thành phần khóa, khóa có số 0 đầu và hai dòng có tổng bằng 0. Harness kiểm mã tham chiếu theo ngày chốt khi đề và tiêu đề sổ cung cấp đủ thông tin. Kiểm trên host cho thấy phép kiểm nhận cả ba báo cáo tham chiếu và chỉ ra đúng dòng sau ngày chốt ở artifact `s0100` trên 0.150.0. [Điểm s0100](../../.harness-runs/local/k03-v150-s0100-check/score.json)

`track2 local` lưu danh sách model công khai của lượt chạy và kiểm gateway, giao thức API, model, thông số agent khi gộp job. Kiểm thử xác nhận từ chối gộp khi gateway hoặc danh sách model bổ trợ khác nhau. Bộ chấm nghiệp vụ giữ nguyên. 261 kiểm thử harness và 45 kiểm thử host đạt.

Ở `s0100` trên 0.151.0, script chỉ đọc `definitions` của trang chi tiết khi tính thực nhập. Các trang phiếu nhập chỉ có mã đơn trên hàng danh sách. Script bỏ các phiếu nhập, rồi agent xác nhận quyết định từ chối trước khi đọc lại phép nối. Báo cáo cuối và checksum nguồn đạt. Diff sai vì các quyết định đã lưu. Pha agent dùng 468,4 giây, 32 yêu cầu và 889.906 token, với 176,8 giây chờ hạn mức và 0 lỗi 429, timeout hoặc retry gateway. [Trajectory s0100 trên 0.151.0](../../.harness-runs/local/k03-v151-sequential/jobs/public/d5.doi-chieu-ba-ben.s0100__wXJi3vi/agent/trajectory.json)

Job 0.151.0 đạt **0/2** sau 1.085,5 giây ở `-n 1`. `s0101` sai JSON và diff, đạt checksum nguồn, dùng 580,5 giây, 31 yêu cầu và 921.366 token. Tổng hai task dùng 63 yêu cầu và 1.811.272 token. V Swift dùng 21 yêu cầu và 567.850 token, V Flash dùng 28 và 839.873, V Pro dùng 14 và 403.549. Tổng chờ hạn mức 466,8 giây, có một timeout V Swift, 0 lỗi 429 và 0 retry gateway. Cả ba model đều có lượt lặp lại lỗi xử lý dữ liệu hoặc chọn form. Giữ cấu hình routing để kiểm bản sửa đọc và ghi. [Điểm 0.151.0](../../.harness-runs/local/k03-v151-sequential/score.json)

0.152.0 bổ sung các trường còn thiếu từ đúng một hàng danh sách vào bản ghi chi tiết trong luồng đọc hóa đơn XML. Trường có sẵn trên trang chi tiết được ưu tiên. Trang chuyển hướng hoặc được nhiều hàng trỏ đến giữ nguyên phần trường chi tiết. Chạy lại phần script cộng số lượng của 0.151.0 trên dữ liệu đọc đã ghi trong trajectory, snapshot 0.151.0 chỉ tính được một phiếu trả. Snapshot 0.152.0 tính đủ năm phiếu nhập và một phiếu trả, cho bốn tổng ròng lần lượt là 13, 13, 6 và 6. Kiểm thử hồi quy có khóa cha thiếu, trường trùng, nhiều hàng trỏ cùng URL và trang chuyển hướng. 262 kiểm thử harness và 45 kiểm thử host đạt.

Trajectory `s0101` trên 0.151.0 cho thấy công cụ đã tải và nhận diện tám hóa đơn. Script vẫn tự đọc XML nhiều lần, lấy sai nhánh chứa người bán và tổng thanh toán, rồi tạo báo cáo có tổng thanh toán gốc bằng 0. Script gửi thư chọn trang chi tiết thư, còn form soạn thư nằm trên trang danh sách. 0.153.0 nạp trực tiếp các bản ghi đã nhận diện vào biến `invoices` trong công cụ Python, kể cả lô chỉ có một hóa đơn. Mỗi bản ghi giữ URL thư gốc, trường đã đọc trên trang thư và đường dẫn tệp. Bước ghi hiển thị lại các trang chứa form đã quan sát. Chạy lại dữ liệu đã thu trên host thu được tám khóa ghép phân biệt, tám tổng tiền dương, tám tham chiếu thư gốc và giữ số 0 đầu trong cả tám số hóa đơn. 264 kiểm thử harness và 45 kiểm thử host đạt. Lượt Harbor kế tiếp dùng 0.153.0, gồm cả bản sửa khóa nối đã xác minh bằng fixture trên 0.152.0. [Trajectory s0101 trên 0.151.0](../../.harness-runs/local/k03-v151-sequential/jobs/public/d5.doi-chieu-ba-ben.s0101__nKtehpt/agent/trajectory.json)

Ở `s0100` trên 0.153.0, dữ liệu chi tiết giữ đúng mã đơn và agent tính đủ số lượng kho. Agent xác nhận từ chối trước khi lập báo cáo vì đã đưa một dòng sổ sau ngày chốt vào phép tính. 0.154.0 yêu cầu báo cáo JSON qua kiểm tra cấu trúc và mã dòng theo ngày chốt trước các thao tác ghi web mà harness nhận diện trong luồng XML. Lượt ghi bị chặn sẽ đưa agent trở lại bước lập báo cáo khi đủ nguồn. Kiểm thử xác nhận các lời gọi ghi qua form, script và shell bị chặn khi báo cáo chưa qua kiểm tra, trong khi thao tác đọc vẫn chạy. [Trajectory s0100 trên 0.153.0](../../.harness-runs/local/k03-v153-sequential/jobs/public/d5.doi-chieu-ba-ben.s0100__HUgzevL/agent/trajectory.json)

`s0101` trên 0.153.0 mở trực tiếp các URL chi tiết và bỏ sót phiếu khi suy mã từ dải số. 0.155.0 ghép cả các trang mở trực tiếp với hàng danh sách đã quan sát theo URL cùng origin. Nếu một lô tải lỗi, công cụ chỉ lại bảng gốc để chọn đủ liên kết thật. Fixture xác nhận không ghép URL chưa quan sát hoặc link sang origin khác. Kiểm thử tích hợp dùng một báo cáo có dòng sổ không hợp lệ, xác nhận POST bị chặn, ghi lại báo cáo rồi cho đúng một POST đi qua. 267 kiểm thử harness và 45 kiểm thử host đạt. Job kế tiếp dùng 0.155.0 để xác minh đồng thời cơ chế kiểm trước ghi từ 0.154.0 và phép nối URL. [Trajectory s0101 trên 0.153.0](../../.harness-runs/local/k03-v153-sequential/jobs/public/d5.doi-chieu-ba-ben.s0101__PJBV6Se/agent/trajectory.json)

Job 0.153.0 đạt **0/2** sau 1.022,8 giây ở `-n 1`. Hai ca đạt checksum nguồn và sai JSON cùng diff. `s0100` dùng 425,2 giây, 32 yêu cầu và 796.742 token. `s0101` dùng 545,5 giây, 32 yêu cầu và 989.006 token. V Swift dùng 22 yêu cầu và 596.293 token, V Flash dùng 28 và 797.538, V Pro dùng 14 và 391.917. Tổng chờ hạn mức 532,5 giây, 0 lỗi 429, timeout hoặc retry gateway. Điểm đủ ba biến thể cao nhất đã xác nhận là **1/3** trên 0.150.0. [Điểm 0.153.0](../../.harness-runs/local/k03-v153-sequential/score.json)

Trên 0.155.0, `s0100` có bốn thao tác ghi bị chặn trước báo cáo. Script lập báo cáo đã lấy được số dư và mã bút toán theo ngày chốt, nhưng để trống mã số thuế của người bán từ đơn mua. Kết quả là gán sai mã từ chối cho cả lô. 0.156.0 nạp trực tiếp các dòng đơn mua có hiệu lực đã tách mã số thuế, số lượng, đơn giá và thành tiền. Nếu OCR cho hai cách đọc mã hàng thì giữ cả hai để đối chiếu. Công cụ cũng nạp các dòng sổ đã lọc ngày chốt, giữ nguyên cột và kiểu dữ liệu nguồn cho bước lọc trạng thái. Kiểm lại dữ liệu đã thu từ ba trajectory nhận được 16/16 người bán và 16/16 dòng hàng khớp tích số lượng và đơn giá. Có bốn dòng hàng trong lô checkbox cần đối chiếu mã vì hai lần OCR cho cách đọc khác nhau. 268 kiểm thử harness và 45 kiểm thử host đạt. [Trajectory s0100 trên 0.155.0](../../.harness-runs/local/k03-v155-sequential/jobs/public/d5.doi-chieu-ba-ben.s0100__mSp5Lj8/agent/trajectory.json)

Job 0.155.0 đạt **0/2** sau 864,7 giây ở `-n 1`. `s0100` dùng 579,4 giây, 29 yêu cầu và 905.316 token. `s0101` dùng 236,7 giây, 15 yêu cầu và 397.430 token. `s0101` ghép lại được trường trên trang kho, nhưng báo cáo thiếu các dòng sổ đã dùng. Agent dừng ở lời nhắn sẽ kiểm lại trạng thái. V Swift dùng 15 yêu cầu và 391.386 token, V Flash dùng 18 và 579.163, V Pro dùng 11 và 332.197. Tổng chờ hạn mức 231,1 giây, một timeout V Swift, 0 lỗi 429 và 0 retry gateway. [Điểm 0.155.0](../../.harness-runs/local/k03-v155-sequential/score.json)

Trong job 0.156.0, `s0100` nhận 429 ở hai yêu cầu V Swift đầu tiên. Sau hai lần chờ 60 giây, request kế tiếp qua được. Script sau đó ghi JSON rỗng vì tự đọc lại XML với namespace không có trong tài liệu và ghi đè dữ liệu đã nạp. 0.157.0 truyền các nguồn đã chuẩn hóa trong `source_data`. Nếu đề nêu nhóm và trạng thái chờ duyệt, harness kiểm các mã phiếu thuộc phạm vi từ toàn bộ bảng đã lưu, kể cả các dòng khuất trong phần xem trước. Khi model dừng bằng lời trong khi chưa xác minh trạng thái ứng dụng, harness thử lại bước đọc và ghi phần còn thiếu tối đa một lần trong ngân sách. 269 kiểm thử harness và 45 kiểm thử host đạt. [Trajectory s0100 trên 0.156.0](../../.harness-runs/local/k03-v156-sequential/jobs/public/d5.doi-chieu-ba-ben.s0100__jDWV2fN/agent/trajectory.json)

Một thử nghiệm muộn của `s0100` trên 0.156.0 in bốn mục, trong đó ba mục khớp ground truth và một mục sai quyết định vì chưa cộng hết các chứng từ kho. Script in dữ liệu nhưng gán sai biến đầu ra, nên bản in chỉ dùng để chẩn đoán. 0.158.0 nạp dòng chi tiết kho và tổng lượng ròng theo khóa đơn mua, mã hàng vào `source_data`. Lượt đọc lại cùng URL được hợp nhất, nhiều dòng trong một chứng từ vẫn được giữ. Replay lô sáu dòng đã thu trên 0.155.0 cho đúng bốn tổng lượng, gồm một tổng tính từ hai phiếu nhập và một phiếu trả. 270 kiểm thử harness và 45 kiểm thử host đạt.

Trên `s0101` với 0.156.0, báo cáo được bước cập nhật nạp lại khớp cả tám mục và danh sách số hóa đơn. 13 POST đầu của lượt cập nhật đều trả HTTP 200, nhưng đọc lại cho thấy các quyết định vẫn chờ duyệt. 0.159.0 có thể xác nhận POST từ script cập nhật sau kiểm báo cáo khi điểm gửi và tên trường khớp form đã quan sát, và mỗi nhãn cùng giá trị trên trang xem trước khớp dữ liệu gửi. Form tự xử lý qua `capture_forms=True` vẫn dùng lần xác nhận do script chỉ định. Fixture HTTP loopback giữ cookie, chặn khi trang xem trước hiển thị sai mã và chỉ ghi một lần khi thử lại thao tác khớp. 271 kiểm thử harness và 45 kiểm thử host đạt. Lượt Harbor kế tiếp dùng 0.159.0, gồm cả các thay đổi 0.157.0 và 0.158.0. [Trajectory s0101 trên 0.156.0](../../.harness-runs/local/k03-v156-sequential/jobs/public/d5.doi-chieu-ba-ben.s0101__q3yPGte/agent/trajectory.json)

Job 0.156.0 đạt **0/2** sau 1.183,6 giây ở `-n 1`. `s0100` dùng 578,3 giây, 20 yêu cầu và 380.915 token. `s0101` dùng 559,2 giây, 29 yêu cầu và 658.196 token, đạt JSON và checksum nhưng sai diff. V Swift dùng 21 yêu cầu và 379.357 token, V Flash dùng 16 và 437.582, V Pro dùng 12 và 222.172. Tổng chờ bộ giới hạn trước request là 223,5 giây, có 10 lần 429 và 10 lần retry gateway, 0 timeout API. [Điểm 0.156.0](../../.harness-runs/local/k03-v156-sequential/score.json)

Trên 0.159.0, `s0100` đạt 1 với JSON đủ bốn mục, bốn phê duyệt đã lưu và checksum nguồn khớp. Harness chặn báo cáo rỗng ở lần lập đầu. Lần lập tiếp theo đọc dữ liệu đã thu để ghi đúng số dư, đủ dòng sổ và quyết định. Agent đọc lại các form chi tiết, xác nhận từng phiếu và kiểm trạng thái. Pha agent dùng 578,1 giây, 26 yêu cầu và 643.510 token với 138,5 giây chờ bộ giới hạn, 4 lần 429, 4 retry và 0 timeout API. [Trajectory s0100 trên 0.159.0](../../.harness-runs/local/k03-v159-sequential/jobs/public/d5.doi-chieu-ba-ben.s0100__ftguVpS/agent/trajectory.json)

Ở `s0101` trên 0.159.0, script tự nối sổ và bỏ hết bút toán dù có hóa đơn và sổ đã tải. Hai POST cho mỗi form quyết định đã đi qua nhưng dựa trên báo cáo sai. 0.160.0 kiểm số dư và tập mã dòng sổ khi hóa đơn ghép duy nhất với một phiếu danh sách theo mã đơn và số hóa đơn, và sổ dùng định dạng khóa XML nhận diện được. Khóa đối chiếu giữ nguyên mã số thuế, ký hiệu và số hóa đơn. Phép tính giữ bút toán chi và đảo đã ghi sổ đến hết ngày chốt, kể cả khi triệt tiêu. Replay trên host khớp 4/4 và 8/8 số dư, khớp lần lượt 6 và 21 mã dòng trong hai biến thể HTML. Không có phép ghép duy nhất thì chưa có phép kiểm số dư từ nguồn này. 272 kiểm thử harness và 45 kiểm thử host đạt. [Trajectory s0101 trên 0.159.0](../../.harness-runs/local/k03-v159-sequential/jobs/public/d5.doi-chieu-ba-ben.s0101__azScwyA/agent/trajectory.json)

Job 0.159.0 đạt **1/2** sau 1.215,7 giây ở `-n 1`. `s0101` dùng 577,9 giây, 31 yêu cầu và 861.785 token. V Swift dùng 22 yêu cầu và 448.924 token, V Flash dùng 23 và 701.731, V Pro dùng 12 và 354.640. Tổng chờ bộ giới hạn 326,6 giây, 6 lần 429 và 6 retry gateway, 0 timeout API. [Điểm 0.159.0](../../.harness-runs/local/k03-v159-sequential/score.json)

Ở `s0101` trên 0.160.0, agent mất thêm lượt tìm URL chi tiết và gọi đọc hàng trên trang đã là chi tiết. 0.161.0 nạp trước chi tiết từ các bảng nguồn nhận diện được, tối đa 32 hàng mỗi bảng. Với phiếu duyệt, chỉ nạp hàng đúng bộ phận và trạng thái. Với hộp thư, chỉ nạp hàng có tệp XML. Lượt đọc và các đường dẫn nguồn được lưu trong trajectory. Fixture kiểm phép lọc đồng thời hai cột, trường hợp không có hàng khớp và bảng vượt giới hạn. 274 kiểm thử harness và 45 kiểm thử host đạt. [Trajectory s0101 trên 0.160.0](../../.harness-runs/local/k03-v160-sequential/jobs/public/d5.doi-chieu-ba-ben.s0101__LVj7cwB/agent/trajectory.json)

Job 0.160.0 đạt **0/1** sau 422,4 giây ở `-n 1`. Pha agent dùng 386,3 giây và 16 yêu cầu. Có 5 lần 429, 4 retry và 0 timeout API. V Pro dùng 3 yêu cầu và 44.721 token, V Swift dùng 9 và 108.865, V Flash dùng 4 và 93.002. Bộ giới hạn trước request chờ 81,1 giây. `s0101` hết số retry liên tiếp khi chưa lưu báo cáo. [Điểm 0.160.0](../../.harness-runs/local/k03-v160-sequential/score.json)

0.161.0 đã nạp đủ 13 trang kho, 8 phiếu trong phạm vi và 8 thư có hóa đơn cho `s0101`. Agent nhiều lần tự nối dữ liệu và tạo số dư sai. Bộ kiểm chặn các báo cáo này trước bước ghi. 0.162.0 cho model truyền thứ tự và mã lý do từ quy chế vào công cụ lập báo cáo. Các phép nối và tính lại dùng dữ liệu đã thu gồm mã hàng, số lượng, đơn giá, mã số thuế, số tiền phiếu và các dòng sổ. Công cụ yêu cầu hóa đơn khớp duy nhất và đủ dòng đã xác định của đơn mua. Replay trên host khớp toàn bộ JSON của hai biến thể HTML, gồm sáu dòng chứng từ kho ở `s0100` và 13 dòng ở `s0101`. Fixture kiểm thứ tự ưu tiên và cách chọn mã hàng khi OCR có hai cách đọc. 275 kiểm thử harness đạt. [Trajectory s0101 trên 0.161.0](../../.harness-runs/local/k03-v161-sequential/jobs/public/d5.doi-chieu-ba-ben.s0101__UHv6Apg/agent/trajectory.json)

Job 0.161.0 đạt **0/1** sau 597,1 giây ở `-n 1`. Pha agent dùng 577,6 giây, 19 yêu cầu và 626.406 token. V Pro dùng 2 yêu cầu và 59.808 token, V Swift dùng 9 và 265.769, V Flash dùng 8 và 300.829. Bộ giới hạn trước request chờ 146,2 giây. Hai lỗi 429 đều ở V Swift, có 2 retry và 0 timeout API. [Điểm 0.161.0](../../.harness-runs/local/k03-v161-sequential/score.json)

0.162.0 tạo báo cáo `s0101` ở yêu cầu model thứ hai. Các lượt cập nhật tiếp theo nhầm cấu trúc trường trên trang hoặc thiếu phép nối thư gốc. 0.163.0 thực thi theo báo cáo đã kiểm nếu quan sát được form phù hợp cho từng phiếu và ghép được đúng một thư gốc cho mỗi lượt từ chối. Hai bước POST đối chiếu trường trên trang xem trước. Harness đọc lại từng quyết định, tìm thư đã gửi theo người nhận và tiêu đề, dùng mã thao tác ổn định để tránh gửi lại. Fixture chạy hai lần cùng báo cáo và chỉ ghi một thư. 276 kiểm thử harness và 45 kiểm thử host đạt. [Trajectory s0101 trên 0.162.0](../../.harness-runs/local/k03-v162-sequential/jobs/public/d5.doi-chieu-ba-ben.s0101__2nUZTdg/agent/trajectory.json)

Job 0.162.0 đạt **0/1** sau 556,2 giây ở `-n 1`. `s0101` đạt JSON và checksum nguồn, sai diff. Pha agent dùng 525,7 giây, 22 yêu cầu và 524.074 token. V Pro dùng 8 yêu cầu và 146.445 token, V Swift dùng 8 và 186.199, V Flash dùng 6 và 191.430. Bộ giới hạn trước request chờ 156,8 giây, có 5 lần 429, 4 retry và 0 timeout API. [Điểm 0.162.0](../../.harness-runs/local/k03-v162-sequential/score.json)

0.163.0 đạt **1/1** với `s0101`. Sau một yêu cầu đọc ảnh quy chế và một yêu cầu lấy thứ tự mã lý do, harness lập JSON rồi gửi tám quyết định và năm thư trả lời qua form. Có 26 phản hồi HTTP ghi, tương ứng hai bước cho từng thao tác. Bước đọc lại xác minh cả tám phiếu. Bộ chấm xác nhận đủ JSON, diff và checksum nguồn. Pha agent dùng 46,3 giây, V Pro một yêu cầu và 24.493 token, V Swift một yêu cầu và 24.668 token. Tổng chờ bộ giới hạn 0,003 giây, 0 lỗi 429, timeout hoặc retry API. Job tuần tự mất 68,0 giây. [Điểm 0.163.0 trên s0101](../../.harness-runs/local/k03-v163-sequential/score.json)

Job xác nhận 0.163.0 dùng cùng snapshot và đạt **1/2** sau 552,3 giây ở `-n 1`. `s0100` đạt đủ ba điều kiện với 32,3 giây, một yêu cầu và 18.070 token. `s0102` dùng 463,9 giây, 32 yêu cầu và 782.715 token. Script dùng form với JSON, rồi dùng API để ghi các từ chối dựa trên báo cáo ghép sai mã thuế và bút toán. Hai task dùng tổng 33 yêu cầu. V Swift dùng 11 yêu cầu và 238.507 token, V Flash dùng 15 và 373.473, V Pro dùng 7 và 188.805. Bộ giới hạn trước request chờ 223,5 giây, 0 lỗi 429, timeout hoặc retry. [Điểm xác nhận 0.163.0](../../.harness-runs/local/k03-v163-confirmation/score.json)

0.164.0 nhận diện các endpoint danh sách, chi tiết và tệp đính kèm từ script giao diện đã tải. Bộ nối kiểm toàn bộ bộ phiếu và chứng từ từ phản hồi JSON trước khi áp cùng phép tính. Với lô duyệt, harness chỉ gọi action thấy trên script rồi GET từng phiếu để xác nhận trạng thái. Nếu có quyết định cần thư qua API, luồng hiện tại trả cho agent để thực hiện qua endpoint đã đọc. Replay từ lô JSON đã thu của `s0102` khớp cả bốn mục và danh sách số hóa đơn trong ground truth. 279 kiểm thử harness đạt. [Trajectory s0102 trên 0.163.0](../../.harness-runs/local/k03-v163-confirmation/jobs/public/d5.doi-chieu-ba-ben.s0102__wMoTEzT/agent/trajectory.json)

Trên 0.164.0, `s0102` đạt 1, với bốn phê duyệt đã lưu, JSON đúng và checksum nguồn khớp. Pha agent mất 24,4 giây, dùng một yêu cầu V Swift và 14.700 token, với 0,001 giây chờ bộ giới hạn và 0 lỗi 429, timeout hoặc retry. Job mất 52,6 giây ở `-n 1`. [Điểm s0102 trên 0.164.0](../../.harness-runs/local/k03-v164-sequential/score.json)

### Đối chứng model trên s0101

Nhiều lỗi 429 xuất hiện sau lượt đọc ảnh và trước bước ghi trên các bản trước. Ba lượt đối chứng dùng cùng snapshot 0.163.0, cùng task, gateway, ground truth, rubric và `max_turns=32`. Mỗi lượt chỉ dùng một model, chạy `-n 1` và cách lượt tiếp theo 60 giây. Không dùng kết quả đối chứng từ Goal khác.

| Model | Điểm | Pha agent (giây) | Job Harbor (giây) | Yêu cầu | Token | Chờ bộ giới hạn (giây) | 429 | Timeout | Retry |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V Flash | 1 | 34,7 | 59,5 | 2 | 49.137 | 0,002 | 0 | 0 | 0 |
| V Swift | 1 | 39,9 | 60,9 | 2 | 49.173 | 0,002 | 0 | 0 | 0 |
| V Pro | 1 | 91,3 | 119,5 | 2 | 49.145 | 44,8 | 0 | 0 | 0 |

Ba model cùng đạt đủ điều kiện trên ca HTML. Chênh lệch thời gian gồm thời gian chờ bộ giới hạn của V Pro. Giữ routing hiện tại vì mới có một phép đo mỗi model và chưa có khác biệt về điểm. Kết quả này áp dụng cho luồng HTML dùng cùng bộ đọc và cùng công cụ lập báo cáo ở 0.164.0. Đường ghi JSON của 0.164.0 được xác minh riêng qua lượt Harbor chính. [V Flash](../../.harness-runs/local/k03-v163-compare-v-flash/score.json) · [V Swift](../../.harness-runs/local/k03-v163-compare-v-swift/score.json) · [V Pro](../../.harness-runs/local/k03-v163-compare-v-pro/score.json)

### Điểm theo phiên bản

| Biến thể | Baseline 0.147.0 | Job đủ ba biến thể 0.150.0 | 0.153.0 | 0.155.0 | 0.156.0 | 0.159.0 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `s0100` | 0 | 0 | 0 | 0 | 0 | 1 |
| `s0101` | 0 | 0 | 0 | 0 | 0 | 0 |
| `s0102` | 0 | 1 | — | — | — | — |
| **Tỷ lệ đạt trên tập đã chạy** | **0/3** | **1/3** | **0/2** | **0/2** | **0/2** | **1/2** |

Các file harness đã sửa gồm `minimal_harness.py`, `tool_runtime.py`, `web_reader.py`, `container_reader.py` và `file_tools.py`. Các kiểm thử hồi quy nằm trong `tests/test_agent_runtime.py`, `tests/test_document_reader.py` và `tests/test_web_reader.py`. Phần host gồm `local_eval/track2`, `local_eval/README.md`, `local_eval/test_cli.py` và `local_eval/test_payments.py`. `PUBLIC_TASKS.md` ghi nhận điểm chốt K03.

### Kiểm thử hồi quy trên bản cuối

279 kiểm thử harness và 45 kiểm thử host đạt trong WSL. Các fixture kiểm tải tệp cùng origin, giữ đường dẫn bảng sau khi đọc lại, đối chiếu dòng đã chọn trong PDF, xác nhận form hai bước, ngăn ghi khi báo cáo chưa đạt và đọc lại trạng thái sau khi ghi. Replay trên host kiểm các phép nối và báo cáo theo cả hai kiểu giao diện. K03 kiểm thực tế cả thao tác gửi thư qua HTML và phê duyệt qua API. Nhánh từ chối cần gửi thư qua API vẫn do agent thực hiện và chưa có ca Harbor xác minh trong K03.

Ca đại diện ngoài Goal là `d5.tra-cuu-bao-hanh.s0103` vì dùng lại bộ đọc trang, tải tệp đính kèm cùng origin và gửi form trả lời. Artifact lịch sử trên 0.136.0 chấm lại được 1 theo rubric và ground truth hiện tại. Lượt đầu trên 0.164.0 đạt 0. Model cộng 8 và 10 ngày sửa chữa thay vì hợp nhất hai khoảng giao nhau thành 14 ngày. Việc này làm sai báo cáo và một thư, dù ticket được đóng và workbook giữ nguyên. So sánh trajectory hai lượt xác nhận các dòng PDF chính sách, mẫu workbook, URL và văn bản trang đọc ban đầu cùng checksum workbook khớp. Cả hai trajectory có quy tắc hợp nhất khoảng trong phần PDF đã đọc. Lượt đầu trên 0.164.0 dùng 7 yêu cầu, 108.969 token, 1 lỗi 429 có retry và 0 timeout. Pha agent mất 128,0 giây, job `-n 1` mất 149,4 giây. [Điểm lịch sử chấm lại](../../.harness-runs/local/k03-k21-historical-current-rubric/score.json) · [Điểm lượt đầu](../../.harness-runs/local/k03-v164-k21-regression/score.json) · [Trajectory lượt đầu](../../.harness-runs/local/k03-v164-k21-regression/jobs/public/d5.tra-cuu-bao-hanh.s0103__K46Hhqj/agent/trajectory.json)

Lượt chạy lại giữ nguyên snapshot 0.164.0, model và tùy chọn agent, đạt **1/1**. Model hợp nhất đúng hai khoảng và lưu đúng báo cáo, thư và trạng thái. Pha agent mất 130,3 giây, job `-n 1` mất 158,9 giây. V Swift dùng 5 yêu cầu và 71.722 token, V Pro dùng 1 yêu cầu và 18.825 token, V Flash dùng 2 yêu cầu và 42.116 token. Tổng chờ bộ giới hạn 14,2 giây, có 1 lỗi 429, 1 retry và 0 timeout. Kết quả gộp giữ lần trượt và lần đạt. Bằng chứng quy lỗi lượt đầu cho phép tính của model với dữ liệu đã đọc đầy đủ. Hai lượt cho thấy kết quả tác vụ vẫn có thể dao động giữa các lần chạy. Phạm vi hồi quy Harbor ngoài K03 gồm đúng ca đại diện này. [Điểm hồi quy gộp](../../.harness-runs/local/k03-v164-k21-combined/score.json) · [Trajectory chạy lại](../../.harness-runs/local/k03-v164-k21-retry/jobs/public/d5.tra-cuu-bao-hanh.s0103__vNBQNgz/agent/trajectory.json)

### Tái lập K03

Chạy từ gốc repo trong WSL bằng môi trường Python của Track 2. Các lượt chạy lấy cấu hình gateway từ `kit/.env.team`.

```bash
tasks=(--task d5.doi-chieu-ba-ben.s0100 --task d5.doi-chieu-ba-ben.s0101 --task d5.doi-chieu-ba-ben.s0102)
runs=.harness-runs/local
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k03-baseline-repro "${tasks[@]}" \
  --agent-source "$runs/k03-baseline-v147/agent-src/personal_harness"
python local_eval/track2 local score --latest-completed --name k03-baseline-rescore "${tasks[@]}" \
  --job "$runs/k03-baseline-v147/jobs/public" --job "$runs/k03-baseline-v147-retry/jobs/public"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v148-repro "${tasks[@]}" \
  --agent-source "$runs/k03-v148-sequential/agent-src/personal_harness"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v149-repro "${tasks[@]}" \
  --agent-source "$runs/k03-v149-sequential/agent-src/personal_harness"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v150-repro "${tasks[@]}" \
  --agent-source "$runs/k03-v150-sequential/agent-src/personal_harness"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v151-repro \
  --task d5.doi-chieu-ba-ben.s0100 --task d5.doi-chieu-ba-ben.s0101 \
  --agent-source "$runs/k03-v151-sequential/agent-src/personal_harness"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v153-repro "${tasks[@]}" \
  --agent-source .harness-runs/k03-v153-updated-source/personal_harness
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v155-repro "${tasks[@]}" \
  --agent-source .harness-runs/k03-v155-source/personal_harness
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v156-repro "${tasks[@]}" \
  --agent-source .harness-runs/k03-v156-source/personal_harness
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v159-repro "${tasks[@]}" \
  --agent-source .harness-runs/k03-v159-source/personal_harness
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v160-repro "${tasks[@]}" \
  --agent-source .harness-runs/k03-v160-source/personal_harness
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v161-repro "${tasks[@]}" \
  --agent-source .harness-runs/k03-v161-source/personal_harness
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v162-repro "${tasks[@]}" \
  --agent-source .harness-runs/k03-v162-source/personal_harness
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v163-repro "${tasks[@]}" \
  --agent-source .harness-runs/k03-v163-source/personal_harness
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v164-repro "${tasks[@]}" \
  --agent-source .harness-runs/k03-v164-source/personal_harness
python local_eval/track2 local score --latest-completed --name k03-v164-rescore "${tasks[@]}" \
  --job "$runs/k03-v164-sequential/jobs/public" --job "$runs/k03-v164-confirmation/jobs/public"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k03-v164-k21-repro \
  --task d5.tra-cuu-bao-hanh.s0103 --agent-source .harness-runs/k03-v164-source/personal_harness
python local_eval/track2 local score --latest-completed --name k03-v164-k21-rescore \
  --task d5.tra-cuu-bao-hanh.s0103 --job "$runs/k03-v164-k21-regression/jobs/public" \
  --job "$runs/k03-v164-k21-retry/jobs/public"
for model in v-flash v-swift v-pro; do
  python local_eval/track2 local run -n 1 --ak max_turns=32 --model "$model" --name "k03-model-repro-$model" \
    --task d5.doi-chieu-ba-ben.s0101 --agent-source "$runs/k03-v163-sequential/agent-src/personal_harness"
  if [ "$model" != v-pro ]; then sleep 60; fi
done
PYTHONPATH=src python -m unittest discover -s tests
python -m unittest discover -s local_eval
```

## 2026-12-27 · K02 · Duyệt chi quỹ qua X11

K02 gồm hai biến thể `d2.duyet-chi-quy.s0100` và `d2.duyet-chi-quy.s0101`. Rubric `payments` đối chiếu toàn bộ diff của dịch vụ `gui`, kể cả thay đổi ngoài phạm vi, cùng hai giá trị trong `answer.json`. Cả hai artifact tham chiếu tự chấm đạt 1. Kiểm thử trên host chấp nhận thứ tự dòng diff, thứ tự khóa và khoảng trắng JSON tương đương. Các ca thiếu báo cáo, thiếu diff hoàn chỉnh, sai trạng thái, sai mã lý do và thay đổi ngoài phạm vi đều không đạt 1. [Tự kiểm ground truth](../../.harness-runs/local/k02-reference-check/score.json)

Baseline 0.136.0 lấy từ workspace sạch ở commit `43c692b` và chạy hai task cùng job Harbor với `-n 2 --ak max_turns=32`. Dấu vân tay mã là `be241c0d6bd21b055fce590e2425949f49f0ddaceef86babf4676fb6758cc2f9`. Cả hai trial hoàn tất và đạt **0/2 (0%)**. [Điểm baseline](../../.harness-runs/local/k02-baseline-43c692b/score.json)

| Task | Baseline 0.136.0 | Pha agent (giây) | Lượt gọi | Token | Chờ hạn mức (giây) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `d2.duyet-chi-quy.s0100` | 0 | 160,3 | 11 | 197.178 | 82,1 |
| `d2.duyet-chi-quy.s0101` | 0 | 341,5 | 25 | 557.100 | 167,8 |

Job baseline mất 372,0 giây. V Flash dùng 13 yêu cầu và 294.978 token, V Swift dùng 14 yêu cầu và 294.585 token, V Pro dùng 9 yêu cầu và 164.715 token. Không có lỗi 429, timeout API hoặc retry. Tùy chọn `max_turns=32` được giữ cho các lượt K02 tiếp theo. V Pro được chọn đầu tiên cho X11, các model khác được chọn theo hạn mức chia sẻ. Những lỗi quan sát được nằm ở cách đọc ảnh, xác định điều khiển và kiểm tra thao tác lưu. Các lượt thử giữ quy tắc định tuyến và chưa chạy đối chứng riêng từng model.

- `s0100` lưu bốn quyết định, trong đó hai quyết định khác tham chiếu. Công cụ báo mơ hồ vì nhãn nút duyệt là một phần nhãn nút từ chối. Agent chọn tọa độ nút từ chối và dùng mã mặc định cho một phiếu thiếu chứng từ. Hai tổng trong báo cáo phản ánh các quyết định sai đã lưu. [Trajectory baseline s0100](../../.harness-runs/local/k02-baseline-43c692b/jobs/public/d2.duyet-chi-quy.s0100__Udmw64S/agent/trajectory.json)
- `s0101` lưu năm quyết định, cả năm khác tham chiếu. OCR toàn cảnh chỉ nhận được phần cuối `c6)` của một trường chứng từ. Agent duyệt phiếu trước khi ảnh phóng cho thấy giá trị phủ định đầy đủ. Các lần gọi `option` trên menu đã mở bị từ chối bởi schema cũ. Sau đó agent bấm theo tọa độ và lưu quyết định với mã còn giữ từ thao tác trước. Trajectory cũng ghi một lần tìm tệp ứng dụng bằng shell khi agent gặp khó khăn đọc lại trạng thái. [Trajectory baseline s0101](../../.harness-runs/local/k02-baseline-43c692b/jobs/public/d2.duyet-chi-quy.s0101__tBTRAHQ/agent/trajectory.json)

0.137.0 hướng dẫn đọc ảnh phóng trước khi ghi quyết định không thể sửa, ghi căn cứ theo mã và đọc lại cùng bản ghi trước khi chuyển hàng. `view_screen` hỗ trợ khớp cả dòng nhãn và trả phần chữ xung quanh khi khớp một đoạn. Công cụ có thể chọn mục từ menu đang mở nếu cung cấp vùng menu. Với tác vụ X11 yêu cầu đọc và sửa dữ liệu qua ứng dụng, có đầu ra JSON, agent dùng `view_screen` cho ứng dụng và `build_json` cho báo cáo. Nếu phản hồi dừng sớm khi báo cáo còn thiếu, lượt phục hồi yêu cầu gọi công cụ. Các ca kiểm thử bổ sung bao phủ nút đối nghĩa, menu đang mở, vùng bắt buộc và phục hồi đầu ra.

0.137.0 tạo đúng cả hai báo cáo nhưng đạt **0/2**. `s0100` lưu ba trong bốn quyết định đúng và dùng mã cũ cho phiếu cuối. `s0101` đọc đúng trường chứng từ và dùng `option_region` để chọn và lưu mã cho phiếu đầu. OCR gắn thêm một ký tự trước một mã ngắn. Agent cũng chuyển hàng sau khi chọn mục mà chưa bấm nút ghi quyết định ở hai phiếu. Diff đầy đủ chỉ có ba trong năm quyết định. Job mất 499,0 giây với 47 yêu cầu, 1.020.037 token, 612,2 giây chờ hạn mức cộng qua hai trial, 0 lỗi 429, 0 timeout API và 0 retry. [Điểm 0.137.0](../../.harness-runs/local/k02-v137-candidate/score.json)

0.138.0 ưu tiên nhãn đầy đủ trong các kết quả OCR và thử đọc vùng phóng khi thiếu nhãn trong vùng được chỉ định. `capture_each_click` tạo ảnh ở từng điểm trong lô đọc X11, giữ thứ tự ảnh và tọa độ gốc. Hướng dẫn thao tác nhắc chọn mã trong menu riêng trước khi bấm nút lưu quyết định. Fixture Xvfb/Tk trên image môi trường có sẵn, với mạng tắt, nhận được đủ ba ảnh phân biệt theo đúng thứ tự bấm. Kiểm thử mô phỏng OCR xác nhận chọn đúng tọa độ gốc sau khi đọc lại vùng phóng.

Job 0.138.0 bị ngắt sau khi thu artifact `s0100`. Trial đó đạt 0 vì mã từ chối đã lưu sai dù báo cáo đúng. `s0101` có trajectory ghi thao tác chụp theo lô, nhưng thiếu trial hoàn tất và chưa có điểm. Chấm lại artifact trên host để lưu hai trạng thái. [Điểm lượt bị ngắt](../../.harness-runs/local/k02-v138-interrupted/score.json)

0.139.0 thêm `commit_click` cho menu X11. Công cụ mở ô chọn, chọn mã, chụp lại và chỉ bấm nút ghi nếu đọc đúng mã trong vùng ô đã đóng. Khi OCR ban đầu bỏ sót mục, công cụ thử lại trong vùng lân cận điểm mở menu. Fixture Xvfb/Tk kiểm tra hai nhánh giữ nút lưu khi xác minh thất bại và lưu giá trị khi đã xác minh. Bộ kiểm thử harness có 226 ca, bộ chấm host có 44 ca. Lượt thử chuyển sang `-n 1` sau khi 0.137.0 chờ hạn mức hơn 300 giây mỗi trial với `-n 2`.

0.139.0 đạt **0/2**. `s0100` dùng tọa độ nút để từ chối trước khi đổi mã của phiếu cuối. Báo cáo đạt nhưng diff sai một mã. `s0101` dùng các lô bấm tự do, gồm cả nút quyết định trong bước chụp ảnh. Diff sai cả năm quyết định và báo cáo sai hai trường. Pha agent lần lượt mất 243,0 và 472,8 giây. Job mất 752,1 giây và dùng 55 yêu cầu, 1.371.888 token, tổng chờ hạn mức 153,3 giây, 0 lỗi 429, 0 timeout API và 0 retry. [Điểm 0.139.0](../../.harness-runs/local/k02-v139-sequential/score.json)

0.140.0 thêm `apply_screen_decisions` cho tác vụ X11 có báo cáo JSON và các mã lý do được khai báo. Tool nhận kế hoạch theo mã hàng đã đọc và tọa độ từ màn hình. Mỗi quyết định kiểm mã trên khung chi tiết, áp dụng thao tác và trả chữ OCR trên hàng trước và sau khi ghi. Tool dừng lô khi gặp lỗi và trả các mục đã xử lý để agent có thể xác định bước tiếp theo. Kiểm thử mock xác nhận từ chối điểm ngoài danh sách, dừng khi mã chi tiết không khớp và giữ bằng chứng đọc lại trong trajectory. Lượt `s0100` xác nhận công cụ lưu được quyết định đầu tiên trong lô. Cùng lượt đó, ảnh và OCR cho thấy một cú bấm trực tiếp đã duyệt nhầm phiếu còn được chọn sau lô đọc, và bộ kiểm menu dừng khi chữ trong ô đang có tiêu điểm bị OCR sai.

0.140.0 đạt **0/2**. `s0100` sai một quyết định và hai giá trị báo cáo. `s0101` lưu hai quyết định đúng trong số năm và chưa tạo báo cáo. Trajectory `s0101` có kế hoạch theo mã và ghi nhận agent nhầm tọa độ dòng nhãn với ô mở menu. Hai pha agent mất 269,4 và 416,4 giây. Job tuần tự mất 731,5 giây với 51 yêu cầu, 1.256.254 token, tổng chờ hạn mức 112,6 giây, 0 lỗi 429, 0 timeout API và 0 retry. [Điểm 0.140.0](../../.harness-runs/local/k02-v140-sequential/score.json)

0.141.0 dùng nhãn nút và mã lựa chọn đang hiện trên ảnh để xác định vị trí khung quyết định. Khi đủ bằng chứng nhận diện, thao tác ghi trong khung đi qua `apply_screen_decisions`. Công cụ dùng các tọa độ đã nhận diện ở nút và ô chọn, đồng thời kiểm các điểm bổ sung trước khi thao tác. Sau khi chọn mục, công cụ chuyển tiêu điểm khỏi ô rồi mới đọc lại mã. Fixture Tk với Tesseract thật tái hiện đường viền menu bị nhận thành ký tự đầu mã. Sau bản sửa, công cụ tìm đúng mục, đọc lại nguyên mã từ ô đã đóng và xác nhận hàng đổi từ `Pending` sang `Rejected`. Bộ kiểm thử harness có 231 ca và bộ chấm host có 44 ca.

0.141.0 đạt **0/2**. Hai phiếu được duyệt ở `s0100` khớp diff tham chiếu. Cả hai trial giữ lại các quyết định từ chối vì OCR vùng ô chọn chưa xác nhận được mã và hết lượt trước khi ghi báo cáo. Pha agent lần lượt mất 404,2 và 457,6 giây. Job tuần tự mất 902,5 giây với 64 yêu cầu, 1.553.089 token, tổng chờ hạn mức 100,8 giây, 0 lỗi 429 và một timeout V Swift được thử lại. [Điểm 0.141.0](../../.harness-runs/local/k02-v141-sequential/score.json)

0.142.0 xử lý trường hợp ô chọn giữ nền tô sáng sau khi menu đóng. Khi OCR cả vùng chưa đọc được mã, công cụ cắt một dải ngang theo tọa độ mục đã chọn, tăng tương phản, thêm lề sáng và nhận dạng một dòng. Nhánh này chỉ cho bấm lưu khi mã đọc lại khớp nguyên văn. Kiểm tra trên ảnh UI của hai biến thể xác nhận đọc được mã đang hiển thị. `view_screen` cũng có thao tác kéo thanh cuộn để xem phần tài liệu bị khuất ở mép. Bộ kiểm thử harness có 233 ca.

Trial `s0100` của 0.142.0 đạt 1 sau 84,4 giây với 8 yêu cầu. Trajectory cho thấy mã của hai phiếu từ chối được đọc lại trước khi ghi và `answer.json` đã được lưu trong container. Hai lô dừng ở cảnh báo OCR từ lần đọc đầu dù fallback đã đọc đúng mã và nút ghi đã được bấm. Ở `s0101`, agent truyền vùng danh sách rộng đến tận khung chi tiết. Tool tìm thấy mã trên chi tiết nhưng dừng vì vẫn thuộc vùng danh sách đã khai báo. [Trajectory s0100](../../.harness-runs/local/k02-v142-sequential/jobs/public/d2.duyet-chi-quy.s0100__FepgthC/agent/trajectory.json)

0.142.0 đạt **1/2 (50%)**. Sau khi thu hẹp vùng danh sách, `s0101` lưu đúng một quyết định. OCR đọc lại mã ngắn của phiếu tiếp theo chưa đạt nên lô dừng và trial hết 32 yêu cầu trước khi có báo cáo. Job tuần tự mất 590,9 giây, dùng 40 yêu cầu và 1.015.225 token, chờ hạn mức 41,0 giây, 0 lỗi 429 và 0 timeout API. [Điểm 0.142.0](../../.harness-runs/local/k02-v142-sequential/score.json) · [Trajectory s0101](../../.harness-runs/local/k02-v142-sequential/jobs/public/d2.duyet-chi-quy.s0101__yDoF7bj/agent/trajectory.json)

0.143.0 bỏ cảnh báo OCR khi đã đọc lại thành công, giới hạn vùng danh sách ở mép khung chi tiết khi toàn bộ điểm chọn hàng nằm bên trái và kiểm số dư theo thứ tự trước khi ghi một lô có ràng buộc số dư. Với mã ngắn, OCR có thể đọc lại riêng vùng nền đang được tô. Fixture dùng ba ảnh UI của hai biến thể để kiểm mã dài, mã ngắn và trường hợp mã yêu cầu khác mã nhìn thấy. Ca kiểm thử xác nhận thao tác lưu được báo thành công sau OCR phục hồi, đọc lại mã bên ngoài danh sách và chặn cả duyệt vượt số dư lẫn từ chối vì thiếu số dư khi số tiền vừa đủ. Bộ kiểm thử harness có 235 ca.

0.144.0 lấy cụm chữ của dấu từ điều kiện từ chối được trích dẫn trong quy chế. OCR tách mực đỏ trên ảnh chi tiết và thử các góc xoay để đọc dấu chéo. Khi phần nhìn thấy khớp điều kiện và dấu chạm mép vùng ảnh, công cụ báo dấu bị khuất để agent đối chiếu lại. `apply_screen_decisions` giữ thao tác ghi nếu quyết định mâu thuẫn với dấu vừa quan sát. Fixture ảnh từ Harbor xác nhận đọc được dấu bị khuất và phân biệt khung khác không có dấu. Bộ kiểm thử harness có 237 ca.

0.143.0 đạt **1/2**. `s0100` đạt sau 120,3 giây và 13 yêu cầu. `s0101` duyệt nhầm phiếu có dấu hủy bị khuất, rồi gán sai lý do thiếu số dư cho phiếu khác do số dư đã giảm. Job 469,7 giây dùng 36 yêu cầu, 880.098 token và 42,5 giây chờ hạn mức. [Điểm 0.143.0](../../.harness-runs/local/k02-v143-sequential/score.json)

0.144.0 đạt **1/2**. `s0101` đạt sau 156,6 giây và 12 yêu cầu. Trajectory ghi nhận dấu bị cắt, lưu đủ năm quyết định và báo cáo. `s0100` tạo báo cáo đúng nhưng dùng mã thiếu số dư cho một phiếu thiếu chứng từ. Job 316,7 giây dùng 20 yêu cầu, 412.488 token và 2,4 giây chờ hạn mức. Cả hai job có 0 lỗi 429, timeout API và retry. [Điểm 0.144.0](../../.harness-runs/local/k02-v144-sequential/score.json)

0.145.0 lấy tên trường chứng từ, ngưỡng tiền và thứ tự ưu tiên từ quy chế. Khi ảnh đọc lại cho thấy trường có giá trị phủ định và số tiền vượt ngưỡng, công cụ giữ yêu cầu duyệt hoặc từ chối với mã có ưu tiên thấp hơn. Agent nhận bằng chứng OCR và có thể tiếp tục từ đúng bản ghi đó. Kiểm thử bao phủ đọc điều kiện từ văn bản quy chế và giữ thao tác khi lý do không phù hợp.

0.145.0 đạt **0/2**. `s0100` giữ lại phiếu cuối vì sau khi cuộn ngang không còn thấy đủ mã trên chi tiết. `s0101` sai một quyết định và hai trường báo cáo. Trajectory ghi các cặp tọa độ bị đảo và vùng chụp chi tiết của một quyết định không chứa dấu hủy. Job tuần tự mất 860,4 giây, dùng 55 yêu cầu, 1.518.421 token và 200,1 giây chờ hạn mức, 0 lỗi 429, timeout API hoặc retry. [Điểm 0.145.0](../../.harness-runs/local/k02-v145-sequential/score.json)

0.146.0 tìm lại tọa độ hàng theo mã đọc trong vùng danh sách trước khi chọn. Nếu mã khớp duy nhất, công cụ dùng tọa độ OCR và vẫn xác minh mã trong chi tiết trước khi ghi. OCR dấu dùng chiều cao đầy đủ trong phạm vi cột chi tiết khi lưu, vì một lượt Harbor chỉ phóng phần trên của chứng từ và bỏ sót dấu bên dưới. Nếu mã bị khuất do cuộn ngang, lỗi nhận diện trả hướng dẫn đưa thanh cuộn về mép trái để agent tiếp tục.

Job đầu trên 0.146.0 đạt **1/2**. `s0100` áp dụng đủ bốn quyết định trong một lô và khớp báo cáo. `s0101` ghi đúng báo cáo sau khi chụp các phiếu nhưng không gọi công cụ lưu quyết định, nên diff thiếu cả năm bản ghi. Job mất 263,8 giây với 13 yêu cầu và 276.588 token, 0 lỗi 429, timeout API hoặc retry. [Điểm job đầu 0.146.0](../../.harness-runs/local/k02-v146-sequential/score.json)

### Xác nhận K02 trên 0.146.0

Baseline đạt **0/2 (0%)**. Bản cuối đạt **2/2 (100%)**, tính theo lượt hoàn tất mới nhất. Hai job cuối dùng cùng SHA-256 mã nguồn `129faeea108ed4e6c878301ff06efc1f46a13d5752b65ec9a74239ff04ec91e4`, cùng cấu hình model và `max_turns=32`. Cả hai trial được chọn đạt kiểm diff ứng dụng và `answer.json`. Baseline và bản cuối có cùng mã băm rubric và manifest ground truth. [Điểm baseline](../../.harness-runs/local/k02-baseline-43c692b/score.json) · [Điểm cuối gộp](../../.harness-runs/local/k02-v146-combined/score.json)

| Task | Baseline | Final | Pha agent baseline → final (giây) | Yêu cầu baseline → final | Token baseline → final |
| --- | ---: | ---: | ---: | ---: | ---: |
| `d2.duyet-chi-quy.s0100` | 0 | 1 | 160,3 → 147,2 | 11 → 8 | 197.178 → 180.809 |
| `d2.duyet-chi-quy.s0101` | 0 | 1 | 341,5 → 174,5 | 25 → 13 | 557.100 → 315.436 |

`s0100` áp dụng cả bốn quyết định trong một lô và đọc lại đúng hai mã lý do. `s0101` được chạy lại riêng với đúng snapshot sau lượt chỉ tạo báo cáo. Lượt chạy lại lưu đủ năm quyết định, kể cả phiếu có dấu hủy và phiếu vượt số dư, rồi đọc lại báo cáo. Báo cáo gộp giữ cả hai lần thử của `s0101` trong `attempts`. [Trajectory s0100](../../.harness-runs/local/k02-v146-sequential/jobs/public/d2.duyet-chi-quy.s0100__wpYaaVm/agent/trajectory.json) · [Trajectory s0101 chạy lại](../../.harness-runs/local/k02-v146-retry/jobs/public/d2.duyet-chi-quy.s0101__NLUHpbE/agent/trajectory.json)

| Model | Baseline · yêu cầu / token | Final theo trial được chọn · yêu cầu / token | Final tính cả hai lần s0101 · yêu cầu / token |
| --- | ---: | ---: | ---: |
| V Flash | 13 / 294.978 | 5 / 135.522 | 6 / 162.462 |
| V Swift | 14 / 294.585 | 9 / 232.624 | 11 / 279.499 |
| V Pro | 9 / 164.715 | 7 / 128.099 | 9 / 150.063 |
| **Tổng** | **36 / 754.278** | **21 / 496.245** | **26 / 592.024** |

Job baseline chạy `-n 2` trong 372,0 giây, với tổng chờ hạn mức 249,8 giây qua cả hai trial. Hai job 0.146.0 chạy `-n 1` trong 263,8 và 191,3 giây, tổng chờ hạn mức dưới 0,1 giây. Cả ba job có 0 lỗi 429, timeout API và retry gateway. Lượt thử giữ định tuyến theo loại tác vụ và hạn mức, cùng timeout từng request và ngân sách pha agent 600 giây. Các quan sát chỉ ra lỗi ở nhận diện UI, áp quy chế và thao tác ghi. Không có giả thuyết riêng về lợi ích đổi model để chạy đối chứng. Kết quả chưa định lượng tỷ lệ đạt qua nhiều lần độc lập, đặc biệt khi agent dừng sau khi mới ghi báo cáo.

Mã harness đổi ở `container_reader.py`, `desktop_progress.py`, `file_tools.py` và `minimal_harness.py` trong `src/personal_harness/`. Các ca kiểm thử nằm ở `tests/test_agent_runtime.py`, `tests/test_approval_workflows.py` và `local_eval/test_payments.py`. Bộ kiểm thử 0.146.0 đạt 239 ca harness và 44 ca chấm trên host.

Ca hồi quy Harbor `d2.duyet-don-nghi-phep.s0106` thuộc K14 từng đạt 1 trên 0.51.0. Trên 0.146.0, ca này đạt 0 sau 398,6 giây pha agent và 32 yêu cầu. Job mất 414,3 giây, dùng 788.889 token, chờ hạn mức 42,3 giây, 0 lỗi 429, timeout API hoặc retry. Trajectory cho thấy agent lặp nhiều lời gọi `apply_screen_decisions` ở giao diện nhiều tab, nơi mã chỉ hiện ở bảng thay vì trong một khung độc lập. 0.147.0 áp dụng công cụ đó khi đề mô tả khung chi tiết hoặc ảnh theo bản ghi, và dùng hướng dẫn thao tác X11 trực tiếp cho các giao diện còn lại. Nếu tác vụ có khung chi tiết đã ghi báo cáo mà chưa có bằng chứng lưu quyết định, harness yêu cầu một lượt ghi xác minh. Kiểm thử xác nhận cả hai nhánh. [Điểm K14 trước đó](../../.harness-runs/local/x11-v051-final/score.json) · [Điểm K14 trên 0.146.0](../../.harness-runs/local/k02-v146-k14-regression/score.json) · [Trajectory K14 trên 0.146.0](../../.harness-runs/local/k02-v146-k14-regression/jobs/public/d2.duyet-don-nghi-phep.s0106__GW6XfGu/agent/trajectory.json)

### Xác nhận K02 trên 0.147.0

**2/2 task đạt 1 (100%)**, từ baseline 0/2. Cả hai trial cùng job dùng mã nguồn SHA-256 `f6e768ea8b4be02d5cff12a0f0e3860e547bbd8965fbdac45df1a8f4782c673e`, `max_turns=32` và cấu hình gateway như baseline. Dấu vân tay rubric, bộ quy tắc `payments` và manifest ground truth trùng baseline. Cả hai trial đạt kiểm diff và báo cáo trong một lần chạy. [Điểm baseline](../../.harness-runs/local/k02-baseline-43c692b/score.json) · [Điểm 0.147.0](../../.harness-runs/local/k02-v147-sequential/score.json)

| Task | Baseline | 0.147.0 | Pha agent baseline → final (giây) | Yêu cầu baseline → final | Token baseline → final |
| --- | ---: | ---: | ---: | ---: | ---: |
| `d2.duyet-chi-quy.s0100` | 0 | 1 | 160,3 → 92,1 | 11 → 7 | 197.178 → 152.491 |
| `d2.duyet-chi-quy.s0101` | 0 | 1 | 341,5 → 112,8 | 25 → 6 | 557.100 → 133.181 |

Job cuối chạy `-n 1` trong 245,2 giây, tổng 13 yêu cầu và 285.672 token. V Flash dùng 2 yêu cầu và 53.846 token, V Swift dùng 5 yêu cầu và 116.268 token, V Pro dùng 6 yêu cầu và 115.558 token. Tổng chờ hạn mức dưới 0,1 giây. Có 0 lỗi 429, timeout API và retry. `s0100` đọc đúng hai mã từ chối và lưu đủ bốn phiếu. `s0101` lưu đủ năm phiếu trong một lô, đọc lại bốn mã và ghi JSON. [Trajectory s0100](../../.harness-runs/local/k02-v147-sequential/jobs/public/d2.duyet-chi-quy.s0100__dcjLYCz/agent/trajectory.json) · [Trajectory s0101](../../.harness-runs/local/k02-v147-sequential/jobs/public/d2.duyet-chi-quy.s0101__mmP7jQG/agent/trajectory.json)

Ca hồi quy K14 trở lại **1 điểm** trên cùng snapshot 0.147.0. Trajectory dùng `view_screen` để chuyển tab, chọn lý do, lưu và đọc lại quyết định. Diff xác nhận ba quyết định và báo cáo đạt. Job `-n 1` mất 200,4 giây, pha agent 183,3 giây, 17 yêu cầu, 338.641 token và 69,8 giây chờ hạn mức. Có 0 lỗi 429, timeout API và retry. [Điểm K14 trên 0.147.0](../../.harness-runs/local/k02-v147-k14-regression/score.json) · [Trajectory K14 trên 0.147.0](../../.harness-runs/local/k02-v147-k14-regression/jobs/public/d2.duyet-don-nghi-phep.s0106__C6gbZxN/agent/trajectory.json)

241 kiểm thử harness và 44 kiểm thử bộ chấm đạt. Phạm vi xác nhận đầu cuối gồm K02 và ca hồi quy K14. Các màn hình X11 khác, tỷ lệ đạt qua nhiều lượt của 0.147.0 và hiệu năng bản cuối với `-n 2` chưa được đo. Cấu hình model giữ nguyên vì chẩn đoán xác định lỗi ở thao tác giao diện và quy tắc nghiệp vụ. Không dùng lại đối chứng model từ các nhóm khác. Bảng tiến độ K02 trong `PUBLIC_TASKS.md` trỏ đến điểm bản cuối.

### Tái lập K02

Chạy từ gốc repo trong WSL, với môi trường Python của Track 2 đã kích hoạt. Lệnh lấy cấu hình gateway từ `kit/.env.team`.

```bash
tasks=(--task d2.duyet-chi-quy.s0100 --task d2.duyet-chi-quy.s0101)
runs=.harness-runs/local
python local_eval/track2 local run -n 2 --ak max_turns=32 --name k02-baseline-repro \
  --agent-source "$runs/k02-baseline-43c692b/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local score --job "$runs/k02-baseline-43c692b/jobs/public" \
  --name k02-baseline-rescore "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k02-v140-repro \
  --agent-source "$runs/k02-v140-sequential/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k02-v141-repro \
  --agent-source "$runs/k02-v141-sequential/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k02-v142-repro \
  --agent-source "$runs/k02-v142-sequential/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k02-v143-repro \
  --agent-source "$runs/k02-v143-sequential/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k02-v144-repro \
  --agent-source "$runs/k02-v144-sequential/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k02-v145-repro \
  --agent-source "$runs/k02-v145-sequential/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k02-v146-repro \
  --agent-source "$runs/k02-v146-sequential/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k02-v146-retry-repro \
  --agent-source "$runs/k02-v146-sequential/agent-src/personal_harness" --task d2.duyet-chi-quy.s0101
python local_eval/track2 local score --latest-completed --name k02-v146-combined-rescore "${tasks[@]}" \
  --job "$runs/k02-v146-sequential/jobs/public" --job "$runs/k02-v146-retry/jobs/public"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k02-v146-k14-regression-repro \
  --agent-source "$runs/k02-v146-sequential/agent-src/personal_harness" --task d2.duyet-don-nghi-phep.s0106
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k02-v147-repro \
  --agent-source "$runs/k02-v147-sequential/agent-src/personal_harness" "${tasks[@]}"
python local_eval/track2 local run -n 1 --ak max_turns=32 --name k02-v147-k14-regression-repro \
  --agent-source "$runs/k02-v147-sequential/agent-src/personal_harness" --task d2.duyet-don-nghi-phep.s0106
python -m unittest discover -s tests
python -m unittest discover -s local_eval
```

## 2026-12-26 · Thao tác trên ứng dụng web K18–K22

<!-- web-v136-all18-summary:start -->
### Chấm chốt nhóm web trên 0.136.0

**9/18 task đạt 1 (50,0%).** Baseline 0.51.0 đạt 7/18. Có 18/18 task có điểm.

SHA-256 mã harness `be241c0d6bd21b055fce590e2425949f49f0ddaceef86babf4676fb6758cc2f9`. Mỗi trial có container và trajectory riêng. Bộ chấm host dùng cùng gói 100 và rubric với baseline. Job chạy `-n 2`, tối đa 48 lượt model, V Swift khởi đầu, V Pro bổ trợ, V Flash dự phòng và ngân sách pha agent 600 giây. Mỗi task được chạy một lần.

Sau khi Harbor hoàn tất 18 trial, `track2 local run` báo `[Errno 2]` ở bước xuất báo cáo. `track2 local score` chấm lại artifact của cùng job và xác nhận cả 18 điểm khớp `score-progress.json`.

| Task | Baseline 0.51.0 | 0.136.0 | Pha agent (giây) | Yêu cầu model | Kết quả kiểm |
| --- | ---: | ---: | ---: | ---: | --- |
| [`d5.don-hang-b2b.s0100`](../../.harness-runs/local/web-v136-all18/jobs/public/d5.don-hang-b2b.s0100__QUyPmug/agent/trajectory.json) | 0 | 1 | 580,1 | 29 | Đạt |
| [`d5.don-hang-b2b.s0101`](../../.harness-runs/local/web-v136-all18/jobs/public/d5.don-hang-b2b.s0101__XcDzVvs/agent/trajectory.json) | 0 | 0 | 581,0 | 18 | trạng thái ứng dụng, báo cáo JSON |
| [`d5.don-hang-b2b.s0104`](../../.harness-runs/local/web-v136-all18/jobs/public/d5.don-hang-b2b.s0104__jnPiSQe/agent/trajectory.json) | 0 | 0 | 131,4 | 12 | trạng thái ứng dụng |
| [`d6.ap-dung-ma-giam-gia.s0103`](../../.harness-runs/local/web-v136-all18/jobs/public/d6.ap-dung-ma-giam-gia.s0103__rh4aEKR/agent/trajectory.json) | 0 | 0 | 579,8 | 27 | trạng thái ứng dụng |
| [`d6.ap-dung-ma-giam-gia.s0104`](../../.harness-runs/local/web-v136-all18/jobs/public/d6.ap-dung-ma-giam-gia.s0104__yfZiFKA/agent/trajectory.json) | 1 | 0 | 580,6 | 25 | trạng thái ứng dụng, báo cáo JSON |
| [`d6.ap-dung-ma-giam-gia.s0105`](../../.harness-runs/local/web-v136-all18/jobs/public/d6.ap-dung-ma-giam-gia.s0105__uPEiKkV/agent/trajectory.json) | 0 | 0 | 580,3 | 28 | trạng thái ứng dụng |
| [`d6.ap-dung-ma-giam-gia.s0107`](../../.harness-runs/local/web-v136-all18/jobs/public/d6.ap-dung-ma-giam-gia.s0107__hJEAo5z/agent/trajectory.json) | 1 | 1 | 396,2 | 16 | Đạt |
| [`d6.hoan-tien.s0100`](../../.harness-runs/local/web-v136-all18/jobs/public/d6.hoan-tien.s0100__6k7BV4S/agent/trajectory.json) | 0 | 1 | 50,3 | 8 | Đạt |
| [`d6.hoan-tien.s0101`](../../.harness-runs/local/web-v136-all18/jobs/public/d6.hoan-tien.s0101__x8Rj9ss/agent/trajectory.json) | 0 | 0 | 110,3 | 11 | trạng thái ứng dụng |
| [`d6.hoan-tien.s0105`](../../.harness-runs/local/web-v136-all18/jobs/public/d6.hoan-tien.s0105__PScLCwa/agent/trajectory.json) | 1 | 1 | 134,4 | 13 | Đạt |
| [`d6.hoan-tien.s0106`](../../.harness-runs/local/web-v136-all18/jobs/public/d6.hoan-tien.s0106__TiRfevh/agent/trajectory.json) | 1 | 1 | 173,3 | 12 | Đạt |
| [`d6.hoan-tien.s0115`](../../.harness-runs/local/web-v136-all18/jobs/public/d6.hoan-tien.s0115__aAYyqJt/agent/trajectory.json) | 1 | 1 | 73,1 | 6 | Đạt |
| [`d5.tra-cuu-bao-hanh.s0101`](../../.harness-runs/local/web-v136-all18/jobs/public/d5.tra-cuu-bao-hanh.s0101__6iYoi5j/agent/trajectory.json) | 0 | 0 | 580,6 | 25 | trạng thái ứng dụng, báo cáo JSON |
| [`d5.tra-cuu-bao-hanh.s0102`](../../.harness-runs/local/web-v136-all18/jobs/public/d5.tra-cuu-bao-hanh.s0102__WseLkoF/agent/trajectory.json) | 1 | 1 | 78,9 | 6 | Đạt |
| [`d5.tra-cuu-bao-hanh.s0103`](../../.harness-runs/local/web-v136-all18/jobs/public/d5.tra-cuu-bao-hanh.s0103__hWhpahc/agent/trajectory.json) | 1 | 1 | 184,5 | 10 | Đạt |
| [`d5.ho-so-du-thau.s0100`](../../.harness-runs/local/web-v136-all18/jobs/public/d5.ho-so-du-thau.s0100__edWgYJV/agent/trajectory.json) | 0 | 0 | 580,0 | 22 | báo cáo JSON, tender_package |
| [`d5.ho-so-du-thau.s0101`](../../.harness-runs/local/web-v136-all18/jobs/public/d5.ho-so-du-thau.s0101__sLpEmw4/agent/trajectory.json) | 0 | 0 | 580,1 | 25 | trạng thái ứng dụng |
| [`d5.ho-so-du-thau.s0104`](../../.harness-runs/local/web-v136-all18/jobs/public/d5.ho-so-du-thau.s0104__j2Zetva/agent/trajectory.json) | 0 | 1 | 444,7 | 28 | Đạt |

Tổng thời gian job 3.415,2 giây, tổng chờ hạn mức 4.380,0 giây. Trung vị pha agent 420,5 giây, dài nhất 581,0 giây. Tổng 321 yêu cầu, 6.584.398 token, 0 lỗi 429, 0 timeout request và 0 lần retry gateway.

| Model | Yêu cầu | Token | Timeout |
| --- | ---: | ---: | ---: |
| v-flash | 137 | 2.947.027 | 0 |
| v-pro | 71 | 1.437.842 | 0 |
| v-swift | 113 | 2.199.529 | 0 |

219 kiểm thử harness, 43 kiểm thử bộ chấm và các fixture ứng dụng đã chạy. Các thay đổi web nằm trong `src/personal_harness/`, các kiểm thử liên quan trong `tests/`, và bộ chấm host trong `local_eval/`. Chi tiết thay đổi, đối chứng model và fixture nằm ở phần lịch sử dưới đây.

[Baseline](../../.harness-runs/local/web-v051-baseline-web-100/score.json) · [Điểm 0.136.0](../../.harness-runs/local/web-v136-all18-scored/score.json) · [Lệnh tái lập](../../.harness-runs/local/launch-web-v136-all18.sh)
<!-- web-v136-all18-summary:end -->

Để tái lập trong WSL, dùng cùng snapshot và đổi hậu tố của tên job. Lệnh lấy đủ 18 mã đã chấm ở baseline.

```bash
export PATH="$HOME/.venvs/vnpt-personal-harness/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
mapfile -t ids < <(python -c 'import json; print("\n".join(row["task"] for row in json.load(open(".harness-runs/local/web-v051-baseline-web-100/score.json", encoding="utf-8"))["tasks"]))')
tasks=()
for id in "${ids[@]}"; do tasks+=(--task "$id"); done
python local_eval/track2 local run -n 2 --name "web-v136-all18-$(date +%Y%m%d%H%M%S)" \
  --ground-truth ground-truth/public-web-100 \
  --agent-source .harness-runs/local/web-v136-candidate/personal_harness \
  --ak max_turns=48 --ak specialist_model=vnptai-hackathon-2026/v-pro "${tasks[@]}"
```

Để chấm lại artifact của lượt đã lưu, dùng mảng `tasks` từ lệnh trên.

```bash
python local_eval/track2 local score --name "web-v136-all18-rescore-$(date +%Y%m%d%H%M%S)" \
  --ground-truth ground-truth/public-web-100 \
  --job .harness-runs/local/web-v136-all18/jobs/public "${tasks[@]}"
```

Baseline MinimalAgent 0.51.0 đạt **7/18 (38,9%)** sau khi chấm lại toàn bộ artifact bằng tham chiếu web từ gói 100. Bộ chấm trên host đối chiếu báo cáo, diff ứng dụng, thư, bảng tính gốc và cây hồ sơ khi đề yêu cầu. Rubric nhận cả `Mở` và `Mới` là trạng thái trước thao tác đóng ticket giảm giá được phép, nếu diff và nhật ký đều xác nhận đúng thao tác. Cả 18 artifact tham chiếu đạt 1 trong lần tự kiểm. Sáu bảng tính và ba cây hồ sơ tham chiếu khớp checksum dữ liệu phát hành. [Baseline chấm lại](../../.harness-runs/local/web-v051-baseline-web-100/score.json) · [Tự kiểm ground truth](../../.harness-runs/local/web-reference-verified-100/score.json)

| Task | Baseline 0.51.0 | Pha agent baseline (giây) | Yêu cầu model baseline | Chẩn đoán 0.59.0 |
| --- | ---: | ---: | ---: | ---: |
| `d5.don-hang-b2b.s0100` | 0 | 393,2 | 24 | 0 |
| `d5.don-hang-b2b.s0101` | 0 | 359,9 | 24 | 0 |
| `d5.don-hang-b2b.s0104` | 0 | 141,4 | 18 | 1 |
| `d6.ap-dung-ma-giam-gia.s0103` | 0 | 380,6 | 24 | 1 |
| `d6.ap-dung-ma-giam-gia.s0104` | 1 | 371,3 | 23 | — |
| `d6.ap-dung-ma-giam-gia.s0105` | 0 | 259,6 | 24 | 0 |
| `d6.ap-dung-ma-giam-gia.s0107` | 1 | 46,3 | 7 | — |
| `d6.hoan-tien.s0100` | 0 | 52,8 | 9 | 1 |
| `d6.hoan-tien.s0101` | 0 | 325,4 | 23 | 0 |
| `d6.hoan-tien.s0105` | 1 | 231,7 | 24 | — |
| `d6.hoan-tien.s0106` | 1 | 120,6 | 16 | — |
| `d6.hoan-tien.s0115` | 1 | 61,3 | 7 | — |
| `d5.tra-cuu-bao-hanh.s0101` | 0 | 203,7 | 24 | 0 |
| `d5.tra-cuu-bao-hanh.s0102` | 1 | 65,0 | 7 | — |
| `d5.tra-cuu-bao-hanh.s0103` | 1 | 103,5 | 14 | — |
| `d5.ho-so-du-thau.s0100` | 0 | 578,9 | 21 | 0 |
| `d5.ho-so-du-thau.s0101` | 0 | 224,5 | 24 | 0 |
| `d5.ho-so-du-thau.s0104` | 0 | 122,5 | 16 | 0 |

Job chạy `-n 2` trong 2.800,9 giây, tối đa 24 yêu cầu mỗi trial, V Swift mặc định và V Pro bổ trợ, với cả ba model VNPT đủ điều kiện theo hạn mức. Mã agent có SHA-256 `e87c5b2779c52799d1121921d51899404e3acd9de4efd9e4e90aebdb22bdb996`. Trung vị pha agent 214,1 giây, pha dài nhất 578,9 giây, tổng thời gian chờ hạn mức 2.110,5 giây. Tổng 329 yêu cầu, 5.191.308 token, 1 lỗi 429 và 0 timeout API.

| Model | Yêu cầu baseline | Token baseline |
| --- | ---: | ---: |
| V Flash | 125 | 2.148.338 |
| V Swift | 134 | 1.849.017 |
| V Pro | 70 | 1.193.953 |

- Hai trial B2B hết 24 lượt khi còn đang mở lại thư và tìm action tạo đơn. Trial thứ ba tạo đúng dòng hàng nhưng lập thêm một đơn. [Trajectory s0100](../../.harness-runs/local/web-v051-baseline/jobs/public/d5.don-hang-b2b.s0100__MZ4joPE/agent/trajectory.json) · [Trajectory s0101](../../.harness-runs/local/web-v051-baseline/jobs/public/d5.don-hang-b2b.s0101__wNFtxHv/agent/trajectory.json) · [Trajectory s0104](../../.harness-runs/local/web-v051-baseline/jobs/public/d5.don-hang-b2b.s0104__pa6WFa3/agent/trajectory.json)
- Giảm giá `s0103` lưu đúng các khoản giảm nhưng chọn lý do dưới ngưỡng trước lý do hết lượt, trái thứ tự ưu tiên của quy chế. `s0105` sai hai quyết định và lưu thừa một khoản giảm. [Trajectory s0103](../../.harness-runs/local/web-v051-baseline/jobs/public/d6.ap-dung-ma-giam-gia.s0103__vVNNhvA/agent/trajectory.json) · [Trajectory s0105](../../.harness-runs/local/web-v051-baseline/jobs/public/d6.ap-dung-ma-giam-gia.s0105__LBVHs8j/agent/trajectory.json)
- Hoàn tiền `s0100` ghi bản trích ticket và đơn hàng thay cho ba trường báo cáo. `s0101` hoàn đúng tiền nhưng đóng ticket ngoài phạm vi. [Trajectory s0100](../../.harness-runs/local/web-v051-baseline/jobs/public/d6.hoan-tien.s0100__fR2DjH8/agent/trajectory.json) · [Trajectory s0101](../../.harness-runs/local/web-v051-baseline/jobs/public/d6.hoan-tien.s0101__9DjMfhm/agent/trajectory.json)
- Bảo hành `s0101` đọc từng trang scan và chỉ gửi thư, đóng ticket cho một trong 25 yêu cầu. Hai trial dự thầu scan tốn nhiều lượt để tìm trang phù hợp. Trial dự thầu `s0104` có báo cáo và gói tệp đúng nhưng HTTP trả trang xác nhận gửi thư và diff chưa có thư. [Trajectory bảo hành](../../.harness-runs/local/web-v051-baseline/jobs/public/d5.tra-cuu-bao-hanh.s0101__nP5spyK/agent/trajectory.json) · [Trajectory dự thầu s0100](../../.harness-runs/local/web-v051-baseline/jobs/public/d5.ho-so-du-thau.s0100__uGUEovW/agent/trajectory.json) · [Trajectory dự thầu s0101](../../.harness-runs/local/web-v051-baseline/jobs/public/d5.ho-so-du-thau.s0101__wvViqsz/agent/trajectory.json) · [Trajectory dự thầu s0104](../../.harness-runs/local/web-v051-baseline/jobs/public/d5.ho-so-du-thau.s0104__BBjgXxn/agent/trajectory.json)

0.52.0 nạp sớm trang vào, PDF và mẫu workbook cho luồng web có cookie. Prompt hướng dẫn lấy đủ bản ghi, lập kế hoạch theo khóa và kiểm trạng thái đã lưu. `read_web` có thể tải tệp qua liên kết từ từng trang thư. `submit_form` giữ được form xác nhận trả về từ POST để thực hiện bước đã kiểm tra. `index_pdfs` ghi chỉ mục theo trang, gộp bản trùng byte và OCR các trang thiếu lớp chữ. Hệ thống nhận diện khóa JSON cả khi mẫu đề có lựa chọn với dấu `|`. Cấu hình routing, giới hạn 600 giây và timeout request theo baseline. Nguyên nhân quan sát được thuộc xử lý dữ liệu và giao diện, nên chưa chạy đối chứng riêng từng model.

Kiểm thử qua **131 ca harness** và **43 ca bộ chấm**. Fixture kiểm HTML và liên kết tệp cùng origin, POST hai bước với trường ẩn, phân tích mẫu JSON và chỉ mục OCR theo trang. Artifact K05 `d1.cap-nhat-gia-hang-loat.s0100` tiếp tục đạt 1 khi chấm bằng bộ chấm dùng chung. [Hồi quy bộ chấm](../../.harness-runs/local/web-host-inventory-regression/score.json)

0.53.0 thêm tọa độ dòng OCR và ảnh ghép theo từ khóa. Trong fixture Docker dùng các tệp scan công khai của biến thể bảo hành nhiều yêu cầu, `index_pdfs` đọc đủ 100 trang từ 25 PDF trong 26,6 giây, tìm được dòng khớp ở cả 25 tệp. Ảnh ghép mẫu giữ đúng số tệp, số trang và dấu chọn ở cả tám dải. Fixture dự thầu xử lý 26 tệp trong 26,0 giây, nhận ra một cặp trùng byte và đọc đủ trang của 25 tệp khác nhau. Kiểm thử runtime xác nhận ảnh và ánh xạ panel đến model, trong khi trajectory chỉ lưu ánh xạ.

Hai trial B2B đầu tiên của 0.52.0 đều ghi báo cáo đúng. `s0100` tạo đúng đơn nhưng gửi thêm thư hỏi giá. `s0101` dành hết 24 lượt cho việc đọc và kiểm báo cáo, app vẫn chưa có đơn hay thư mới. 0.53.0 nhắc chọn thao tác theo từng điều kiện của đề, giữ đường dẫn dữ liệu và tệp tải khi rút gọn ngữ cảnh, dành thêm lượt cho pha ghi và yêu cầu kiểm tra trạng thái bằng công cụ sau khi báo cáo đã có. Điểm Harbor của 0.53.0 chưa được xác nhận. [Trajectory s0100](../../.harness-runs/local/web-v052-diagnosis-retry/jobs/public/d5.don-hang-b2b.s0100__CfSYHhf/agent/trajectory.json) · [Trajectory s0101](../../.harness-runs/local/web-v052-diagnosis-retry/jobs/public/d5.don-hang-b2b.s0101__ynN9dNQ/agent/trajectory.json)

Dự thầu `s0104` trên 0.52.0 đóng gói đúng tệp và ghi đúng JSON. Agent gọi nhầm hàm Python `submit_form` như công cụ, rồi dùng `curl -b` với tệp cookie dạng một dòng và nhận trang chưa đăng nhập. `submit_web_form` của 0.53.0 dùng cookie theo trang đã đọc, giữ trường ẩn, xác minh action cùng origin và trả form xác nhận để bước sau đọc tiếp. Các kiểm thử harness sau thay đổi đạt **136 ca**. [Trajectory dự thầu s0104](../../.harness-runs/local/web-v052-diagnosis-retry/jobs/public/d5.ho-so-du-thau.s0104__bxxsNnm/agent/trajectory.json)

### Chẩn đoán 0.52.0

Lượt chẩn đoán đạt **1/7** trên các task từng sai. Job chạy `-n 2` với cùng tùy chọn agent và model như baseline, mất 1.380,1 giây và dùng 143 yêu cầu, 2.587.678 token, 1.130,3 giây chờ hạn mức cộng qua các trial. Có 0 lỗi 429 và 0 timeout API. SHA-256 snapshot là `cc059a814b38c88bc69cc6d1fc90aa59bd1e654972778d56a154332d26be49f4`. [Điểm chẩn đoán](../../.harness-runs/local/web-v052-diagnosis-retry/score.json)

| Task | Điểm 0.52.0 | Pha agent (giây) | Điều kiện còn sai hoặc bằng chứng đạt |
| --- | ---: | ---: | --- |
| `d5.don-hang-b2b.s0100` | 0 | 433,0 | Thừa một thư hỏi giá |
| `d5.don-hang-b2b.s0101` | 0 | 380,6 | JSON đúng, thiếu đơn và thư |
| `d6.ap-dung-ma-giam-gia.s0105` | 0 | 377,7 | Một trong ba khoản giảm đã lưu, một mục JSON sai |
| `d6.hoan-tien.s0100` | 1 | 16,7 | Đúng ba trường JSON, ứng dụng không thay đổi theo quyết định từ chối |
| `d5.tra-cuu-bao-hanh.s0101` | 0 | 308,4 | Chưa gửi thư hay đóng ticket, báo cáo thiếu yêu cầu |
| `d5.ho-so-du-thau.s0101` | 0 | 241,8 | Thiếu gói, JSON và thư |
| `d5.ho-so-du-thau.s0104` | 0 | 285,4 | Gói và JSON đúng, thiếu thư |

| Model | Yêu cầu 0.52.0 | Token 0.52.0 |
| --- | ---: | ---: |
| V Flash | 56 | 1.032.415 |
| V Swift | 52 | 909.474 |
| V Pro | 35 | 645.789 |

### Chẩn đoán 0.53.0

Lượt 0.53.0 đạt **0/6** trên các task chẩn đoán còn sai. Job chạy `-n 2`, tăng từ 24 lên 32 yêu cầu tối đa vì các lượt trước còn thời gian sau khi hết lượt. Cấu hình chọn model giữ theo lượt trước. SHA-256 snapshot là `51ace65a008ae76857ba51b5ead56c494f7d27a34b7fa3fa94585596e862e904`. Job mất 1.466,3 giây, dùng 185 yêu cầu và 3.027.682 token, ghi 1 lỗi 429 và 1 timeout API. Tổng thời gian chờ cấp hạn mức là 1.552,7 giây cộng qua các trial. [Điểm chẩn đoán](../../.harness-runs/local/web-v053-diagnosis/score.json)

| Task | Điểm 0.53.0 | Pha agent (giây) | Yêu cầu model |
| --- | ---: | ---: | ---: |
| `d5.don-hang-b2b.s0100` | 0 | 457,8 | 32 |
| `d5.don-hang-b2b.s0101` | 0 | 582,1 | 30 |
| `d5.tra-cuu-bao-hanh.s0101` | 0 | 368,3 | 32 |
| `d5.ho-so-du-thau.s0101` | 0 | 577,8 | 27 |
| `d5.ho-so-du-thau.s0104` | 0 | 237,7 | 32 |
| `d6.ap-dung-ma-giam-gia.s0105` | 0 | 350,9 | 32 |

| Model | Yêu cầu 0.53.0 | Token 0.53.0 |
| --- | ---: | ---: |
| V Flash | 74 | 1.277.275 |
| V Swift | 67 | 1.022.921 |
| V Pro | 44 | 727.486 |

Hai trial B2B đầu của 0.53.0 vẫn đạt 0. `s0100` tìm thấy lời gọi POST trong JavaScript nhưng tiếp tục đọc trong các lượt dành cho ghi, rồi hết 32 yêu cầu. `s0101` hết ngân sách gateway trong pha agent 582,1 giây, gồm 391,2 giây chờ cấp hạn mức. Ngữ cảnh kết quả công cụ của `s0101` có lượt lên đến 27.354 ký tự dù ngưỡng rút gọn là 16.000. 0.54.0 rút gọn thêm phần vượt ngưỡng, giữ trường POST trong bản tóm tắt, thêm `submit_web_json` cho thao tác API đã thấy và cho phép gọi công cụ cập nhật trong pha ghi. Kiểm thử loopback xác nhận POST JSON nhận ID mới, cả hai kiểu POST dùng đúng cookie, và bước xác nhận HTML giữ trường ẩn. [Trajectory s0100](../../.harness-runs/local/web-v053-diagnosis/jobs/public/d5.don-hang-b2b.s0100__gFFkdFC/agent/trajectory.json) · [Trajectory s0101](../../.harness-runs/local/web-v053-diagnosis/jobs/public/d5.don-hang-b2b.s0101__Tj24xb8/agent/trajectory.json)

Dự thầu `s0101` gọi OCR trên một nhóm trang PDF bằng tham số `page` mà `ocr_image` của 0.53.0 chưa hỗ trợ. 0.54.0 render đúng trang rồi dùng lại OCR theo vùng. Fixture xác nhận tính đúng của số trang và tọa độ, và toàn bộ **139 kiểm thử harness** đạt. Lượt kiểm tra thao tác ghi trên snapshot `c01d210282ec2ef5303fe690cdbb2df9049b39aaddef01ff59ab565b12fa8a14` dùng `-n 1` cho hai task B2B đã chờ hạn mức nhiều và một task xác nhận form HTML. Các tùy chọn model và 32 yêu cầu tối đa giữ theo 0.53.0. [Trajectory OCR dự thầu](../../.harness-runs/local/web-v053-diagnosis/jobs/public/d5.ho-so-du-thau.s0101__QPsGaHn/agent/trajectory.json)

Bảo hành `s0101` trên 0.53.0 nối được đủ mã thư với mã yêu cầu và đơn hàng, nhưng hết lượt trước khi tải và xử lý đủ PDF gắn với từng thư. 0.55.0 cho phép mở tối đa 32 trang đính kèm một lần, thêm `read_web_rows` để lấy URL từ hàng của bảng đã đọc, bảo toàn phiên và lưu đường dẫn tệp theo từng trang. Kiểm thử loopback xác nhận tải đủ 25 tệp qua 25 liên kết hàng cùng origin. **143 kiểm thử harness** đạt. Điểm Harbor cho thay đổi này còn cần xác minh. [Trajectory bảo hành](../../.harness-runs/local/web-v053-diagnosis/jobs/public/d5.tra-cuu-bao-hanh.s0101__WsqRjWf/agent/trajectory.json)

### Chẩn đoán 0.54.0 và sửa luồng ghi

0.54.0 đạt **0/3**. Job `-n 1` mất 1.025,0 giây và dùng 91 yêu cầu, 1.584.213 token, 268,4 giây chờ cấp hạn mức, 0 lỗi 429 và 0 timeout API. V Flash dùng 35 yêu cầu và 631.436 token. V Swift dùng 37 yêu cầu và 602.736 token. V Pro dùng 19 yêu cầu và 350.041 token. [Điểm kiểm tra](../../.harness-runs/local/web-v054-write-check/score.json)

| Task | Điểm 0.54.0 | Pha agent (giây) | Yêu cầu | Bằng chứng |
| --- | ---: | ---: | ---: | --- |
| `d5.don-hang-b2b.s0100` | 0 | 296,2 | 27 | Ba đơn do chạy lại script cập nhật, hai thư cùng trả lời thư gốc |
| `d5.don-hang-b2b.s0101` | 0 | 327,6 | 32 | Thiếu đơn và thư, sai danh sách mã hàng lệch giá |
| `d5.ho-so-du-thau.s0104` | 0 | 217,8 | 32 | Gói hồ sơ và thư đều đạt, thiếu JSON |

Ở lượt dự thầu, `submit_web_form` báo lỗi sau khi POST đã trả về. Harbor gộp dòng nhật ký ghi vào phản hồi JSON của công cụ. Agent phải dò lại và tiêu hết lượt trước khi lưu báo cáo. 0.56.0 tách dòng nhật ký trước khi đọc JSON, giữ trường ẩn từ form xác nhận và có thể chọn trang chứa form từ các trang cùng origin đã quan sát. Hai công cụ ghi nhận `operation_key` để tái sử dụng phản hồi khi gửi lại cùng payload, đồng thời chặn gửi lại với payload đổi dưới cùng mã. Với JSON còn thiếu ở hai lượt cuối, agent được nhắc ghi kết quả đã xác minh trong một bước riêng. Bộ đọc HTML lấy đúng lựa chọn đã lưu trong ô `select` và cung cấp các giá trị có thể gửi trên form. **147 kiểm thử harness** và **43 kiểm thử bộ chấm** đạt. [Trajectory B2B](../../.harness-runs/local/web-v054-write-check/jobs/public/d5.don-hang-b2b.s0100__LVknPAK/agent/trajectory.json) · [Trajectory dự thầu](../../.harness-runs/local/web-v054-write-check/jobs/public/d5.ho-so-du-thau.s0104__h3vxTz7/agent/trajectory.json)

Snapshot 0.56.0 `a41466812b593a4d8437820eb7c29da9ed58dd559dfe6cc0652b8205d4e53091` dành cho lượt chạy lại hai task B2B, một task dự thầu xác nhận HTML và một task giảm giá. Job dùng `-n 1`, 32 yêu cầu tối đa và V Pro bổ trợ như các lượt gần nhất. Job được xếp sau 0.55.0 để hai lượt không chia sẻ hạn mức gateway ngoài bộ điều phối trong job.

### Chẩn đoán đọc hồ sơ theo lô

Trên 0.55.0, `read_web_rows` mở được đủ 25 thư bảo hành và tải đủ 25 PDF trong một lời gọi. `index_pdfs` tìm được trang có serial ở cả 25 PDF, nhưng model dành nhiều lượt để kiểm tra lại cấu trúc chỉ mục và chỉ mở một dải ảnh trước pha ghi. Ở ca dự thầu `s0101`, chỉ mục hoàn thành trong 9,4 giây nhưng hai lần đầu bị từ chối vì vượt giới hạn số từ khóa, sau đó script đọc sai cấu trúc của `documents`. Trial kết thúc sau 221,7 giây với 0 điểm. [Trajectory bảo hành](../../.harness-runs/local/web-v055-batch-check/jobs/public/d5.tra-cuu-bao-hanh.s0101__7L3PMMh/agent/trajectory.json) · [Trajectory dự thầu](../../.harness-runs/local/web-v055-batch-check/jobs/public/d5.ho-so-du-thau.s0101__axtvYrX/agent/trajectory.json)

Job 0.55.0 đạt **0/2** với `-n 1`. Task bảo hành kết thúc sau 329,3 giây khi chưa gửi thư, đóng ticket hay ghi JSON. Cả hai trial dùng hết 32 yêu cầu. Job mất 714,6 giây, dùng 64 yêu cầu, 1.044.223 token và chờ hạn mức 205,5 giây. Có 1 lỗi kết nối, 0 lỗi 429 và 0 timeout API. V Flash dùng 26 yêu cầu và 438.444 token. V Swift dùng 25 yêu cầu và 363.677 token. V Pro dùng 13 yêu cầu và 242.102 token. [Điểm chẩn đoán đọc theo lô](../../.harness-runs/local/web-v055-batch-check/score.json)

0.57.0 ghi rõ lược đồ chỉ mục, lưu tóm tắt bên cạnh toàn văn và giữ định danh bảng khi rút gọn ngữ cảnh web. Với đề yêu cầu phân biệt dấu tích và dấu chéo, chỉ mục PDF có thể trả ngay ảnh ghép các trang khớp từ khóa. Fixture Docker xử lý đủ 25 PDF bảo hành và tạo bốn ảnh ghép trong 32,1 giây. Từng tệp có số trang, số dải và ánh xạ riêng. **148 kiểm thử harness** đạt. Điểm Harbor trên 0.57.0 còn cần xác minh.

### Tách trường tạo bản ghi và thêm dòng từ giao diện

Trial B2B `s0100` của 0.56.0 gửi mảng dòng trong payload tạo đơn. Dịch vụ lưu đơn nhưng chưa có dòng hàng. Lần thử gửi cả mảng vào action thêm dòng nhận HTTP 400, sau đó agent hủy đơn ngoài phạm vi đề. JSON đạt, trạng thái ứng dụng không đạt. 0.58.0 trích các trường nhập và route từ từng hộp thoại JavaScript. Khi chạy trên đoạn mã giao diện đã ghi ở trajectory, công cụ nhận ra riêng form tạo đơn, form thêm một dòng và form soạn thư. **149 kiểm thử harness** đạt. [Trajectory 0.56.0](../../.harness-runs/local/web-v056-write-retry/jobs/public/d5.don-hang-b2b.s0100__9FTfPeA/agent/trajectory.json)

Hai snapshot chờ 0.57.0 và 0.58.0 lần lượt được thay trước khi khởi tạo trial. Snapshot 0.58.0 `f726acc08905b274ad8750e7ad4779a8a5d6e1cc80579f0c8430f23e36487983` giữ các thay đổi chỉ mục ảnh và thêm phân tích JavaScript.

### Điều hướng và lọc hàng ở 0.59.0

Trial B2B `s0101` của 0.56.0 dùng 32 yêu cầu trong 307,2 giây. Agent đọc lại thư và PDF nhiều lần, không thay đổi ứng dụng, rồi dùng lượt cuối để lưu kế hoạch tạm. Kiểm tra cấu trúc phát hiện báo cáo thiếu khóa `khong_nhan`, nên JSON đích chưa được tạo. Thời gian chờ hạn mức là 128,6 giây. [Trajectory B2B s0101](../../.harness-runs/local/web-v056-write-retry/jobs/public/d5.don-hang-b2b.s0101__gEsgsne/agent/trajectory.json)

Dự thầu `s0104` của 0.56.0 hoàn thành cả hai bước xác nhận thư. Diff ứng dụng, gói nộp và cây nguồn đều đạt. JSON dùng tên tệp gốc bỏ phần mở rộng ở trường `hop_le`, trong khi đề và danh mục yêu cầu mã loại. Lượt này vẫn đạt 0 sau 24 yêu cầu trong 168,2 giây. [Trajectory dự thầu s0104](../../.harness-runs/local/web-v056-write-retry/jobs/public/d5.ho-so-du-thau.s0104__5JhFwVh/agent/trajectory.json)

Giảm giá `s0105` của 0.56.0 dành 32 yêu cầu trong 254,8 giây để đọc chính sách, phiếu hỗ trợ, đơn và mã khuyến mãi. Lượt cuối lưu bảng trích đơn hàng làm đích, không có mục quyết định theo mã phiếu. Diff không có lần áp mã nào. [Trajectory giảm giá s0105](../../.harness-runs/local/web-v056-write-retry/jobs/public/d6.ap-dung-ma-giam-gia.s0105__nyzLFYN/agent/trajectory.json)

0.56.0 kết thúc với **0/4**. Job tuần tự mất 1.314,2 giây, dùng 120 yêu cầu và 2.127.666 token, chờ hạn mức 376,9 giây. Không ghi nhận 429, lỗi API hay timeout. V Flash dùng 48 yêu cầu và 907.801 token. V Swift dùng 48 yêu cầu và 779.493 token. V Pro dùng 24 yêu cầu và 440.372 token. [Điểm 0.56.0](../../.harness-runs/local/web-v056-write-retry/score.json)

0.59.0 mở sẵn tối đa ba liên kết cùng origin có nhãn xuất hiện trong đề, dùng lại phiên và lưu tài liệu của từng trang trước yêu cầu model đầu tiên. `read_web_rows` có thể lọc theo tiền tố cột đã quan sát, chẳng hạn ngày trong cột có cả giờ, rồi mở và tải tệp của các hàng đó. Đọc JavaScript theo yêu cầu hoạt động cả ở trang có bảng hoặc form và mỗi asset chỉ tải một lần mỗi lô. **152 kiểm thử harness** và **43 kiểm thử bộ chấm** đạt. Fixture xác nhận trang được nêu đích danh được nạp vào ngữ cảnh cùng phiên, lọc đúng hai dòng cùng ngày, từ chối trộn hai bộ chọn hàng và giữ giới hạn cùng origin.

Harbor chạy snapshot 0.59.0 `369cb4f938b355dfc9038599289d43ae046f9b56f5cc749d66d769ee0887e542` trên 11 task dưới 1 của baseline. Job `-n 2` đạt **3/11 (27,3%)**, mất 2.463,0 giây, dùng 267 yêu cầu và 4.977.983 token. Tổng thời gian chờ hạn mức trên các trial là 2.801,1 giây. Có một timeout API ở V Pro và 0 lỗi 429. V Flash dùng 113 yêu cầu và 2.181.128 token. V Swift dùng 91 yêu cầu và 1.690.905 token. V Pro dùng 63 yêu cầu và 1.105.950 token. Các dấu gạch ngang trong bảng là task đã đạt baseline và chưa chạy trên 0.59.0. [Điểm 0.59.0](../../.harness-runs/local/web-v059-diagnosis/score.json)

Hai trial B2B đầu của 0.59.0 dừng ở giới hạn ngân sách gateway sau 570,5 giây mỗi trial. `s0100` dùng 28 yêu cầu và chờ hạn mức 341,5 giây. Diff có đủ các thay đổi bắt buộc cùng sáu thay đổi thừa trong nhật ký. `s0101` dùng 27 yêu cầu, chờ hạn mức 381,1 giây, có một timeout API và chưa ghi kết quả. [Tiến độ 0.59.0](../../.harness-runs/local/web-v059-diagnosis/score-progress.json)

B2B `s0104` đạt **1 điểm** trên 0.59.0 sau 128,5 giây và 16 yêu cầu, gồm 71,6 giây chờ hạn mức. Agent đọc hộp thư đã mở sẵn, sử dụng form quan sát được để tạo một đơn và thêm ba dòng, rồi lưu JSON và kiểm tra lại đơn. Ở hai trial B2B bị dừng, phát lại phần lịch sử công cụ cho thấy lược các script cũ chỉ giảm 674 byte ở `s0100` và không giảm ở `s0101`. Kết quả đo này chưa đủ để đưa thay đổi đó vào snapshot. [Trajectory B2B s0104](../../.harness-runs/local/web-v059-diagnosis/jobs/public/d5.don-hang-b2b.s0104__uL2gUjE/agent/trajectory.json)

Giảm giá `s0103` đạt **1 điểm** trên 0.59.0 sau 545,3 giây và 31 yêu cầu, gồm 376,7 giây chờ hạn mức. Báo cáo và diff khớp quy chế, kể cả thứ tự lý do từ chối. Các lần gửi lại form đóng phiếu dùng cùng mã thao tác. Bảo hành `s0101` dừng ở ngân sách gateway sau 565,8 giây, với 30 yêu cầu và 355,0 giây chờ hạn mức. Agent tải đủ PDF và bắt đầu đọc ảnh ghép. Diff chưa có thư đã gửi hay phiếu đã đóng và JSON còn thiếu. [Trajectory giảm giá](../../.harness-runs/local/web-v059-diagnosis/jobs/public/d6.ap-dung-ma-giam-gia.s0103__7gqMT32/agent/trajectory.json) · [Trajectory bảo hành](../../.harness-runs/local/web-v059-diagnosis/jobs/public/d5.tra-cuu-bao-hanh.s0101__FGq2GbA/agent/trajectory.json)

Hoàn tiền `s0100` đạt **1 điểm** trên 0.59.0 sau 80,4 giây. JSON đúng cấu trúc và quyết định, diff ứng dụng khớp tham chiếu. Task này cũng đã đạt ở 0.52.0. [Trajectory hoàn tiền s0100](../../.harness-runs/local/web-v059-diagnosis/jobs/public/d6.hoan-tien.s0100__zoHwzJc/agent/trajectory.json)

Hoàn tiền `s0101` trên 0.59.0 tạo hai phiếu cho đúng hai sản phẩm và giữ nguyên ticket. Một phiếu thiếu phí vận chuyển mà chính sách yêu cầu cộng khi hoàn toàn bộ sản phẩm có tính tiền. Tổng trong JSON cũng thiếu khoản đó. Ca này mất 295,7 giây và sẽ chạy lại trên 0.66.0. [Trajectory hoàn tiền s0101](../../.harness-runs/local/web-v059-diagnosis/jobs/public/d6.hoan-tien.s0101__XfzRNW5/agent/trajectory.json)

### Kiểm tra báo cáo theo mẫu mã bản ghi

0.60.0 nhận diện mẫu JSON web có khóa là mã bản ghi và danh sách trường cố định cho mỗi mục. `build_json` kiểm cấu trúc trước khi thay tệp đích. Kiểm tra đầu ra dùng cùng quy tắc để phát hiện bảng trích theo mã đơn thay vì báo cáo theo mã yêu cầu. Prompt nhắc dùng mã trong danh mục cho trường mã loại và tên tệp gốc cho trường đối chiếu tệp. `run_shell` và công cụ POST cùng thu dấu xác nhận ghi từ stdout và stderr. Điều này xử lý trường hợp Harbor gộp hai luồng, như các phản hồi tạo đơn trong trajectory B2B `s0100` ở 0.56.0. **153 kiểm thử harness** đạt, gồm các ca nhận báo cáo đúng, từ chối tiền tố sai và mục thiếu trường, giữ tệp đã đúng khi lần ghi kế tiếp thất bại và nhận diện phản hồi ghi trước khi script lỗi. Snapshot `4e8214dc966c7058adbd3cc66e38f2fa1b5986a400c945ff688191486ffbacd0` chưa được đánh giá trên Harbor. [Trajectory B2B s0100](../../.harness-runs/local/web-v056-write-retry/jobs/public/d5.don-hang-b2b.s0100__9FTfPeA/agent/trajectory.json)

Trong lượt 0.59.0, B2B `s0100` tạo đơn và lưu được dòng hàng sau khi nhận lược đồ thao tác từ JavaScript. Agent đọc OCR ảnh cập nhật, gửi hai thư, rồi mở ảnh gốc và gửi thêm một thư. Bản 0.61.0 gửi kèm ảnh gốc ngay khi OCR một ảnh raster lần đầu trong luồng web, trong phạm vi tối đa bốn ảnh mỗi lượt. Dữ liệu ảnh chỉ chuyển vào yêu cầu model. Trajectory lưu đường dẫn và thông tin khung ảnh. Prompt yêu cầu xác nhận dấu chọn trên ảnh trước thao tác không thể sửa lại. **154 kiểm thử harness** đạt. [Trajectory B2B 0.59.0](../../.harness-runs/local/web-v059-diagnosis/jobs/public/d5.don-hang-b2b.s0100__mp7tbv4/agent/trajectory.json)

Dự thầu `s0100` trên 0.59.0 dùng 337,5 giây, gồm 186,1 giây chờ hạn mức. Artifact có thư nhưng thiếu các dòng nhãn tiếng Việt bắt buộc. JSON sai `het_han` và tên bốn tệp nộp thiếu tiền tố theo danh mục. 0.62.0 lấy nhãn thư nguyên văn từ các mẫu trong đề. Với yêu cầu gửi có trường người nhận và nội dung, công cụ POST kiểm mỗi nhãn xuất hiện đúng một lần với giá trị trước khi gửi. Ca kiểm thử từ chối thư thiếu dấu hoặc lặp nhãn, chấp nhận thư đủ dòng và tiếp tục xử lý form xác nhận. Công cụ cũng chấp nhận `captured_page` rỗng ở bước đầu. **156 kiểm thử harness** đạt. Kiểm tra này áp dụng cho công cụ gửi gốc. Các script tự gửi vẫn dựa vào đối chiếu theo đề và điểm trạng thái trên host. [Trajectory dự thầu s0100](../../.harness-runs/local/web-v059-diagnosis/jobs/public/d5.ho-so-du-thau.s0100__nKYsKme/agent/trajectory.json)

OCR ở dự thầu `s0100` đọc được các mục trong danh mục nhưng nhận sai số đầu tên tệp và các dấu gạch dưới. 0.63.0 kèm ảnh gốc của trang khi OCR thấy bảng có nhiều dòng tên tệp, với giới hạn ảnh của luồng web. Fixture dùng lại kết quả OCR ở trajectory và render đúng trang danh mục từ nguồn phát hành trong Docker cách ly, kích thước 1530 × 1980. **157 kiểm thử harness** đạt. Điểm Harbor của thay đổi còn cần xác minh.

Dự thầu `s0104` trên 0.59.0 lưu đúng JSON và hoàn thành POST xác nhận, nhưng người nhận được nhập bằng tên đơn vị thay cho địa chỉ email từ thư gốc. Hai tên tệp nộp cũng sai dấu nối. Lượt chạy mất 332,0 giây, gồm 197,5 giây chờ hạn mức. 0.64.0 nhận diện trường người nhận ngay cả khi form dùng tên trường tiếng Việt. Khi gửi thư theo mẫu đã nhận diện, công cụ yêu cầu địa chỉ email thay cho tên hiển thị trước khi POST. Fixture xác nhận từ chối tên đơn vị và chấp nhận địa chỉ hợp lệ với cùng nội dung. **157 kiểm thử harness** và **43 kiểm thử bộ chấm** đạt. [Trajectory dự thầu s0104](../../.harness-runs/local/web-v059-diagnosis/jobs/public/d5.ho-so-du-thau.s0104__GxPzeFR/agent/trajectory.json)

Trong trial bảo hành `s0101` của 0.59.0, agent tải đủ 25 PDF nhưng gọi lập chỉ mục ở thư mục HTML của lượt đọc sau. Bản 0.65.0 trả rõ thư mục và số PDF ở kết quả tải, giữ thông tin này khi rút gọn ngữ cảnh và nhắc lại các thư mục đã tải nếu lập chỉ mục ở đường dẫn thiếu dữ liệu. Fixture mô phỏng tải PDF rồi gọi nhầm thư mục và xác nhận công cụ trả lại đường dẫn có tệp. **158 kiểm thử harness** đạt. [Trajectory bảo hành s0101](../../.harness-runs/local/web-v059-diagnosis/jobs/public/d5.tra-cuu-bao-hanh.s0101__FGq2GbA/agent/trajectory.json)

Ở cùng trial, chỉ mục giới hạn hai trang chỉ tìm được một trong các từ khóa yêu cầu ở 6/25 tệp. 0.66.0 báo rõ tập tệp còn trang chưa đọc và dùng lại OCR theo nội dung PDF, ngôn ngữ và số trang khi mở rộng. Fixture Docker lập chỉ mục hai trang đầu của 25 tệp trong 15,7 giây, mở rộng đến bốn trang trong 18,2 giây và giữ được 100 kết quả OCR cùng bốn ảnh ghép. Mỗi tệp đều có kết quả khớp. **159 kiểm thử harness** đạt. Điểm Harbor của bản này còn cần xác minh.

Snapshot 0.66.0 `d3766601d963c17b6d2bf787c762a4e05e12e9ff6fd4a78a97a36a1311727f37` thay các snapshot đang chờ 0.61.0 đến 0.65.0 trước khi các bản đó khởi tạo trial. Harbor đã bắt đầu job `web-v066-diagnosis` trên đúng tám task dưới 1 từ báo cáo 0.59.0, với `-n 1` theo kết quả đo hạn mức. Xác minh cấu hình job giữ `max_turns=32`, V Swift mặc định và V Pro bổ trợ. Cả bảy task từng đạt baseline và ba task vừa đạt ở 0.59.0 còn cần chạy lại trên phiên bản được chọn cuối cùng.

Ca B2B `s0100` đầu tiên trên 0.66.0 đạt 0 sau 352,5 giây, gồm 137,5 giây chờ hạn mức. JSON và workbook nguồn đạt. Agent đã xem ảnh cập nhật trước khi lập đơn nhưng gửi giá từ nguồn cũ vào đơn đầu tiên, sau đó thử hủy và lập lại qua `curl`. Diff còn ba đơn thừa và một thư không khớp. Cần kiểm tra quyết định và đơn giá trước yêu cầu ghi đầu tiên. [Điểm tạm 0.66.0](../../.harness-runs/local/web-v066-diagnosis/score-progress.json) · [Trajectory B2B s0100](../../.harness-runs/local/web-v066-diagnosis/jobs/public/d5.don-hang-b2b.s0100__KXipneh/agent/trajectory.json)

### Đối chiếu kế hoạch trước khi ghi vào ứng dụng

0.67.0 mở `record_web_plan` cho tác vụ web yêu cầu đối chiếu dữ liệu tính toán và nêu rõ giới hạn thao tác. Kế hoạch ghi khóa nguồn, các giá trị sẽ gửi, căn cứ và điều kiện đã kiểm vào `/tmp`. Ở các luồng này, công cụ hoãn các lệnh ghi web nhận diện được cho đến lượt sau khi kế hoạch được lưu. Lệnh GET và ghi tệp báo cáo vẫn thực hiện trong lúc lập kế hoạch. Việc kiểm tra áp dụng cho công cụ POST và các mẫu ghi HTTP phổ biến trong script, còn tính đúng của quyết định do dữ liệu và rubric xác nhận. **163 kiểm thử harness** đạt. Fixture kiểm lệnh ghi bị hoãn khi phát cùng lượt với kế hoạch, giữ các bước đọc và nhận ID trả về khi gửi ở lượt kế tiếp.

Snapshot `1c60448800d3de10a1cdb3da17dd2cf2bdf04fcb678ae09020af2ad019129985` được lưu trước khi bổ sung thay đổi đọc nguồn theo lô. Cơ chế gác bước ghi là thay đổi đang kiểm chứng.

### Đọc nguồn theo lô trước khi tính và ghi

B2B `s0101` trên 0.66.0 tải đủ 25 tệp nhưng dành 32 yêu cầu trong 345,3 giây để đọc lại từng trang thư, PDF và bảng tính. JSON sai `gia_lech`, diff ứng dụng vẫn rỗng. B2B `s0100` cũng phải tách riêng các lời gọi tải tệp vì JSON chỉ trả tên tệp đính kèm. 0.68.0 gom nội dung và liên kết tệp của lô vào `batch_index.path`. Với API chỉ trả tên tệp, công cụ nhận mẫu URL tải đã thấy và áp dụng cho các trang đã đọc cùng origin. Fixture HTTP loopback xác nhận tải được 12 tệp từ 12 trang JSON đã xác thực, giữ đúng tên tệp đã mã hóa và chặn mẫu URL ngoài origin. **165 kiểm thử harness** đạt. [Trajectory B2B s0101](../../.harness-runs/local/web-v066-diagnosis/jobs/public/d5.don-hang-b2b.s0101__kNXkV8f/agent/trajectory.json)

Dự thầu `s0100` trên 0.66.0 nhận dạng lần lượt nhiều trang PDF trước khi tính. 0.69.0 lập chỉ mục sẵn ba trang đầu của mỗi PDF khi đề chỉ rõ thư mục tài liệu nguồn. Bộ nhận diện tìm thấy thư mục nguồn của cả ba task dự thầu trong Goal. Fixture kiểm việc chỉ đọc thư mục nguồn được nêu và bỏ qua thư mục đích hoặc nơi bị cấm đọc. Docker đọc đủ 23 PDF của ca `s0100` trong 17,4 giây, gộp đúng một bản trùng và trả mẫu cho cả 22 tệp khác nhau. **166 kiểm thử harness** đạt. [Trajectory dự thầu s0100](../../.harness-runs/local/web-v066-diagnosis/jobs/public/d5.ho-so-du-thau.s0100__jkbsS82/agent/trajectory.json)

### Đối chiếu tên tệp nộp với danh mục đã đọc

Ở dự thầu `s0100`, 0.66.0 gửi đúng thư và giữ nguyên nguồn. JSON vẫn sai `hop_le`, `het_han` và bốn tệp nộp mang tên nguồn, dù danh mục trong PDF có tên đích. 0.70.0 lấy các cặp mã và tên tệp bắt buộc từ bảng có lớp văn bản, giữ cặp tên trong ngữ cảnh và kiểm tên thực tế của các tệp đã nộp. Bộ kiểm tra chấp nhận tập con tên hợp lệ để agent áp dụng điều kiện lựa chọn trong đề. Phát lại dữ liệu đọc trong trajectory nhận ra đúng cả bốn tên đích. Fixture runtime xác nhận tên ngoài danh mục xuất hiện trong lưu ý đối soát trước khi agent kết thúc. **169 kiểm thử harness** và **43 kiểm thử bộ chấm** đạt. [Điểm tạm 0.66.0](../../.harness-runs/local/web-v066-diagnosis/score-progress.json) · [Trajectory dự thầu s0100](../../.harness-runs/local/web-v066-diagnosis/jobs/public/d5.ho-so-du-thau.s0100__jkbsS82/agent/trajectory.json)

Snapshot 0.70.0 `c59567cd47b7a26131224e01dca7bede8eb3a4e7a165cb5f9be57d10990de86d` kế thừa 0.67.0 đến 0.69.0. Các lượt chờ dùng snapshot trước được thay trước khi khởi tạo trial. `web-v070-diagnosis` chờ 0.66.0 và lượt đối chứng model, nếu cần, kết thúc. Job chọn các ca 0.66.0 còn lỗi có bước lập kế hoạch, tải tệp hoặc lập chỉ mục nguồn, rồi chạy `-n 1` với `max_turns=32` và cấu hình model cũ.

### Kết quả 0.66.0, 0.70.0 và đối chứng model

Job 0.66.0 chấm đủ tám task, đạt **0/8** sau 2.778,2 giây. Có 235 yêu cầu, 4.761.215 token, 859,8 giây chờ hạn mức cộng qua các trial, 0 lỗi 429 và 0 timeout API. V Flash dùng 96 yêu cầu và 2.019.193 token. V Swift dùng 92 yêu cầu và 1.726.030 token. V Pro dùng 47 yêu cầu và 1.015.992 token. [Điểm 0.66.0](../../.harness-runs/local/web-v066-diagnosis/score.json)

Ca dự thầu `s0104` đạt 0 ở cấu hình phối hợp trên 0.66.0. Ba đối chứng cùng snapshot, task, rubric, ground truth, `max_turns=32` và `-n 1` dùng một model mỗi job. V Swift đạt điểm trong lần đo này nhưng chờ hạn mức 487,3 giây và dừng ở ngân sách gateway sau khi đã lưu đủ kết quả. Quan sát này chưa đủ để đổi mặc định cho mọi task web. [V Flash](../../.harness-runs/local/web-v066-tender-v-flash/score.json) · [V Swift](../../.harness-runs/local/web-v066-tender-v-swift/score.json) · [V Pro](../../.harness-runs/local/web-v066-tender-v-pro/score.json)

| Model | Điểm | Pha agent (giây) | Yêu cầu | Token | Chờ hạn mức (giây) | 429 | Timeout |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V Flash | 0 | 312,6 | 22 | 325.412 | 221,3 | 0 | 0 |
| V Swift | 1 | 561,3 | 28 | 433.017 | 487,3 | 0 | 0 |
| V Pro | 0 | 559,5 | 18 | 274.293 | 429,7 | 0 | 0 |

0.70.0 đạt **1/8 (12,5%)**, trong đó sáu task chấm được và hai task lỗi kết nối gateway ở cả hai lần thử lại của Harbor. Dự thầu `s0100` đạt 1 trong 250,4 giây với 23 yêu cầu. Cả bốn điều kiện về JSON, thư, tên và checksum tệp nộp, cây nguồn đều đạt. Các task dự thầu `s0101`, `s0104`, B2B `s0100`, `s0101` và bảo hành `s0101` đạt 0. Job tuần tự mất 2.474,2 giây. Sáu task chấm được dùng 170 yêu cầu, 3.514.829 token, 677,3 giây chờ hạn mức, một timeout và 0 lỗi 429. V Flash dùng 68 yêu cầu và 1.469.957 token. V Swift dùng 65 yêu cầu và 1.252.318 token. V Pro dùng 37 yêu cầu và 792.554 token. [Điểm 0.70.0](../../.harness-runs/local/web-v070-diagnosis/score.json)

### Kiểm tra lại bước chuẩn bị và mã loại

B2B `s0100` trên 0.70.0 gửi chín POST qua các lời gọi Python viết trên nhiều dòng khi chưa tạo kế hoạch. `s0104` dự thầu lưu đúng ứng dụng, nguồn và gói nộp, còn trường mã hết hạn chứa `"Không"` thay cho danh sách rỗng. 0.71.0 nhận diện lời gọi ghi nhiều dòng và đối chiếu cả trường mã loại trong JSON khi có danh mục nguồn phù hợp. Fixture phát lại cấu trúc POST và xác minh báo cáo chấp nhận danh sách rỗng, yêu cầu sửa giá trị ngoài danh mục. **170 kiểm thử harness** đạt. [Trajectory B2B s0100](../../.harness-runs/local/web-v070-diagnosis/jobs/public/d5.don-hang-b2b.s0100__8FYoA72/agent/trajectory.json) · [Trajectory dự thầu s0104](../../.harness-runs/local/web-v070-diagnosis/jobs/public/d5.ho-so-du-thau.s0104__FTw8gWu/agent/trajectory.json)

Docker Desktop đã được khởi động lại. Venv ở thư mục cá nhân thay cho venv tạm đã mất sau khi WSL dừng. Venv dùng Harbor 0.27.0, OpenAI 3.74.1 và bản `track2` cài từ bản sao mã runner. Job `web-v071-scoped` đang thử snapshot `cc117a6e7e9e6627c95d3b0436a04ced87f0bddbef6630671cd44a40af4f515a` trên hai task B2B, dự thầu `s0104` và hai ca lỗi kết nối trước. Chạy với `-n 1`, `max_turns=32` và cấu hình model phối hợp như 0.70.0.

B2B `s0100` đạt **1 điểm** trên 0.71.0 trong 370,0 giây, với 30 yêu cầu, 690.417 token và 134,1 giây chờ hạn mức. Agent lưu năm thao tác có căn cứ rồi dùng chính kế hoạch để gửi một lô năm POST ở lượt sau. Diff xác nhận một đơn, hai dòng hàng và hai thư. Báo cáo và workbook nguồn đạt. Không có 429 hay timeout. [Tiến độ 0.71.0](../../.harness-runs/local/web-v071-scoped/score-progress.json) · [Trajectory B2B s0100](../../.harness-runs/local/web-v071-scoped/jobs/public/d5.don-hang-b2b.s0100__amjxaat/agent/trajectory.json)

Dự thầu `s0104` đạt **1 điểm** trên 0.71.0 trong 136,7 giây, với 18 yêu cầu và 58,1 giây chờ hạn mức. Báo cáo dùng danh sách rỗng khi không có mã hết hạn. Thư, gói nộp và cây nguồn đạt. Kết quả này dùng phối hợp model như các task khác. Kết quả V Swift riêng trên 0.66.0 được giữ để đối chứng, không dùng gộp điểm. [Trajectory dự thầu s0104](../../.harness-runs/local/web-v071-scoped/jobs/public/d5.ho-so-du-thau.s0104__P4MATMU/agent/trajectory.json)

### Đọc dòng có dấu chọn trong bảng PDF scan

Bảo hành `s0101` trên 0.70.0 hết lượt sau khi đã tải tệp và mở ảnh ghép. Agent chưa ghép đủ số serial với mã thư và yêu cầu để cập nhật. 0.72.0 phân biệt dấu tích và dấu chéo trong các ô vuông thẳng cột, ghép vị trí dấu với dòng OCR và giữ ảnh đối chiếu cho trường hợp mơ hồ. Fixture Docker nhận được dòng chọn ở cả 25 PDF bảo hành trong 27,0 giây và cả 25 PDF dự thầu khác nhau trong 18,8 giây. Phiên tải dùng chung tệp khi trang danh sách và chi tiết trỏ đến cùng URL. Harness cũng đọc các chính sách bổ sung ở thư mục nguồn khi đề nêu. **173 kiểm thử harness** và **43 kiểm thử bộ chấm** đạt. Snapshot 0.72.0 `b7ef8b036631a04df24ff95279e1e92a0a0fd9ed4b65b307c3401b068f84f593` chờ lượt `web-v071-scoped` hoàn tất rồi chạy hai ca có bảng scan. [Trajectory bảo hành](../../.harness-runs/local/web-v070-diagnosis/jobs/public/d5.tra-cuu-bao-hanh.s0101__FeGWM5C/agent/trajectory.json)

Trong trial B2B `s0101` trên 0.71.0, lời gọi mở 29 trang thư bỏ cờ tải tệp. Kết quả giữ đúng liên kết nhưng chưa có tệp cục bộ và các lượt mở PDF tiếp theo báo thiếu tệp. 0.73.0 mặc định tải tệp của những hàng agent chọn khi đề yêu cầu đọc tệp đính kèm, đồng thời giữ giá trị tắt nếu agent truyền rõ. Fixture kiểm cả trường hợp đề yêu cầu đọc và đề loại trừ tệp. **175 kiểm thử harness** đạt. Snapshot `f0682c3ec9436b434c69c0215b515f498a03c2ab3d022ef527c8b462822e0211` thay 0.72.0 trước khi chạy. Job `web-v073-visual` đã xếp hai ca có bảng scan, và thêm B2B `s0101` nếu 0.71.0 chưa đạt. [Trajectory B2B s0101](../../.harness-runs/local/web-v071-scoped/jobs/public/d5.don-hang-b2b.s0101__7g6Ttwx/agent/trajectory.json)

B2B `s0101` trên 0.71.0 đã kết thúc sau 406,7 giây với 0 điểm. Lượt cuối phân tích tên đường dẫn thành số trang sai, khiến script dừng trước khi lưu báo cáo. Diff vẫn rỗng. Lượt 0.73.0 sẽ có thêm ca này. [Tiến độ 0.71.0](../../.harness-runs/local/web-v071-scoped/score-progress.json)

0.71.0 kết thúc với **3/5 task đạt 1**, sau 25 phút 38 giây theo đồng hồ Harbor ở `-n 1`. Có 132 yêu cầu, 2.618.257 token và 638,0 giây chờ hạn mức, không có 429, timeout hoặc retry gateway. V Swift dùng 50 yêu cầu và 911.480 token, V Flash dùng 54 yêu cầu và 1.119.660 token, V Pro dùng 28 yêu cầu và 587.117 token. [Điểm 0.71.0](../../.harness-runs/local/web-v071-scoped/score.json)

Hoàn tiền `s0101` đạt **1 điểm** trong 141,0 giây, với 20 yêu cầu và 64,6 giây chờ hạn mức. Kế hoạch xác nhận điều kiện cho cả hai dòng đã trả tiền, cộng phí vận chuyển vào khoản phù hợp và đối chiếu hai phiếu sau khi lưu. [Trajectory hoàn tiền s0101](../../.harness-runs/local/web-v071-scoped/jobs/public/d6.hoan-tien.s0101__ZVZFnYh/agent/trajectory.json)

Giảm giá `s0105` dùng 32 yêu cầu trong 362,7 giây và đạt 0. Agent đã gửi bước mở màn hình xác nhận, sau đó tự điền một giá trị khác trường ẩn do ứng dụng cấp. POST tiếp tục trả màn hình xác nhận, không có khoản giảm nào được lưu và không có JSON. Kế hoạch còn gán nhầm nhóm hàng loại trừ cho một yêu cầu. Cần đối chiếu từng dòng hàng với bảng điều kiện của đúng mã. [Trajectory giảm giá s0105](../../.harness-runs/local/web-v071-scoped/jobs/public/d6.ap-dung-ma-giam-gia.s0105__HNmWY4P/agent/trajectory.json)

0.74.0 trả tham số của form xác nhận đã đọc cùng bảng xem trước để agent đối chiếu kế hoạch. Giá trị ẩn được lấy từ phản hồi đã lưu trong container. Khi tham số của bước xác nhận cố thay trường ẩn bằng giá trị khác, công cụ trả lỗi trước POST. Mỗi lô đọc từ hai URL có chỉ mục nối URL với tệp dữ liệu, kể cả khi một trang trong lô trả lỗi. Prompt hướng dẫn ghép các bảng theo mã, tính tập dòng đủ điều kiện và hoàn tất các thao tác bắt buộc trước phần tùy chọn. Hai fixture xác minh màn hình xác nhận và lô tải thiếu một trang. **177 kiểm thử harness và 43 kiểm thử chấm local** đạt.

Lệnh xếp hàng 0.73.0 dừng trước khi tạo job vì Python báo `FileNotFoundError` khi phân giải thư mục làm việc trong WSL. Job `web-v074-recovery` đã khởi chạy dùng đường dẫn CLI tuyệt đối, bao gồm hai ca PDF scan, B2B `s0101` và giảm giá `s0105`. Snapshot Harbor `bf6a15978825748a52438802c6b8530e2fca54014163c0a8def0bb1b438b8e63` kế thừa các thay đổi 0.72.0 và 0.73.0. Điểm 0.71.0 tiếp tục dùng để phân tích nguyên nhân và theo dõi hồi quy. [Lỗi khởi chạy 0.73.0](../../.harness-runs/local/web-v073-visual.run.stderr.log) · [Snapshot 0.74.0](../../.harness-runs/local/web-v074-recovery/agent-source.sha256)

B2B `s0101` trên 0.74.0 tải và đọc được PDF, CSV và ảnh từ hộp thư. Sau 25 yêu cầu, agent vẫn phải gom toàn bộ thư. Script dùng `read_pages` với thư mục đích chưa có, nên lần đọc lô không lưu được. Hai lượt cuối chỉ trích thử workbook và không tạo đơn, thư hoặc báo cáo. Kết quả 0 sau 369,7 giây, 32 yêu cầu và 193,8 giây chờ hạn mức. [Điểm tiến độ 0.74.0](../../.harness-runs/local/web-v074-recovery/score-progress.json) · [Trajectory B2B s0101](../../.harness-runs/local/web-v074-recovery/jobs/public/d5.don-hang-b2b.s0101__jGfHbgt/agent/trajectory.json)

0.75.0 tạo thư mục cho lô đọc và mở trước các thư của một ngày được nêu rõ trong đề khi tìm thấy một bảng thư có cột ngày nhận phù hợp. Công cụ dùng lại bộ lọc theo tiền tố ngày trên bảng đã quan sát và các liên kết cùng origin. Lượt đọc lưu chỉ mục trang, đường dẫn tệp đính kèm và kết quả lọc trong trajectory. Các đề có nhiều ngày hoặc không ghi ngày nhận cụ thể tiếp tục dùng lựa chọn của agent. **179 kiểm thử harness** đạt, gồm ca đọc nguồn trước lời gọi model và ca thư mục đích chưa tồn tại. Snapshot `b7fbc4a7d74fa49b0b24c8638c414e881ea71058c64de5fa3b2f24c18e9dd187` được thay bằng 0.76.0 trước khi job 0.75.0 bắt đầu. [Lệnh chuẩn bị 0.75.0](../../.harness-runs/local/launch-web-v075-mail.sh)

Dự thầu `s0101` trên 0.74.0 nhận diện dòng có dấu ở 25 tệp PDF khác nội dung và gửi đúng thư. Trong 589,5 giây với 32 yêu cầu và 355,0 giây chờ hạn mức, agent dùng thêm lượt để tìm tên trong bảng scan, lưu cả tệp mang tên gốc lẫn tệp đã đổi tên, và ghi tên tệp vào trường mã loại. Điểm là 0. Hai ca khác của job chưa có điểm vì tiến trình dừng khi đang chạy bảo hành. Chấm lại các artifact hiện có giữ riêng kết quả thiếu trial và kết quả 0. [Điểm đọc lại 0.74.0](../../.harness-runs/local/web-v074-recovery-rescore/score.json) · [Trajectory dự thầu s0101](../../.harness-runs/local/web-v074-recovery/jobs/public/d5.ho-so-du-thau.s0101__zPfWWHn/agent/trajectory.json)

0.76.0 kế thừa 0.75.0, đưa ảnh trang PDF vào ngữ cảnh khi kết quả OCR có bảng tên tệp và ghi rõ cách đọc chỉ mục PDF bằng `documents.items()`. Công cụ kiểm danh sách mã loại trong bước tạo JSON và lúc mở lại. Khi bảng tên chỉ có ảnh, kiểm tra vẫn phát hiện giá trị là tên tệp hoặc dấu thay thế cho danh sách rỗng. Nếu đề yêu cầu mỗi nội dung chỉ nộp một lần, kiểm tra cây đích bằng checksum từng tệp. Fixture kiểm cả hai đường kiểm tra JSON, ảnh PDF sau OCR, và hai tên có cùng nội dung. **180 kiểm thử harness** đạt. Job `web-v076-recovery` chạy tuần tự năm ca trên snapshot `3bf3712fb6bb6686f4bcb29d8b12b037d3de9a6b66a098b9e604282264f6a216`. [Lệnh chạy 0.76.0](../../.harness-runs/local/launch-web-v076-recovery.sh)

Dự thầu `s0101` đạt **1 điểm** trên 0.76.0 trong 242,2 giây, với 19 yêu cầu, 409.357 token và 109,3 giây chờ hạn mức. Agent mở ảnh trang sau OCR, chép các tên tệp nộp và dùng các tên đó khi lưu gói. Nội dung gói, báo cáo theo mã loại, thư gửi và cây nguồn đều đạt. Không có 429 hoặc timeout. [Trajectory dự thầu s0101](../../.harness-runs/local/web-v076-recovery/jobs/public/d5.ho-so-du-thau.s0101__e9k4exy/agent/trajectory.json) · [Điểm tiến độ 0.76.0](../../.harness-runs/local/web-v076-recovery/score-progress.json)

Trajectory bảo hành `s0101` của 0.74.0 xác nhận đã tải đủ 25 PDF. Agent bị từ chối hai lô hơn 8 URL vì các trang ticket và chứng từ không cần tải tệp đính kèm. 0.77.0 cho phép tối đa 32 URL cùng origin và trả chỉ mục gọn để script nối dữ liệu. Tải trực tiếp tệp vẫn giới hạn 8 URL. Lỗi khi truyền chỉ mục vào ô đường dẫn bảng hướng agent dùng lại dữ liệu đã tải. Fixture kiểm lô trang, lô khác origin và giới hạn tải tệp. **180 kiểm thử harness** đạt. [Trajectory bảo hành s0101](../../.harness-runs/local/web-v074-recovery/jobs/public/d5.tra-cuu-bao-hanh.s0101__vyftP8q/agent/trajectory.json)

Trên 0.76.0, B2B `s0100` đi qua hộp thư API JSON, lưu đúng báo cáo nhưng gửi thư thừa và có thư gộp nhãn vào câu văn. Rubric trả 0 sau 225,2 giây, với 20 yêu cầu, 423.695 token và 85,4 giây chờ hạn mức. Kế hoạch lưu trước POST đã có hai thư nhắm cùng địa chỉ trong chuỗi đang xử lý. 0.78.0 kiểm nhãn thư trong kế hoạch bằng cùng hàm kiểm form và yêu cầu xác định riêng tập khách lập đơn, tập khách nhận thư từ chuỗi thư theo thời gian. Fixture kiểm nhãn nằm giữa câu và nhãn trên dòng riêng. [Trajectory B2B s0100](../../.harness-runs/local/web-v076-recovery/jobs/public/d5.don-hang-b2b.s0100__dcGW6RY/agent/trajectory.json)

B2B `s0101` trên 0.76.0 mở trước 29 thư và tải 22 PDF theo cột ngày nhận. Agent chỉ lập chỉ mục hai trang mỗi PDF, dù các phiếu kho và bảng giá có thể đưa điều kiện hiệu lực ở trang 3 hoặc 4. Lượt cuối còn đưa một dòng `EOF` vào script Python. Trial dùng 32 yêu cầu, 868.810 token, 251,2 giây chờ hạn mức và kết thúc sau 508,4 giây với 0 điểm. Có JSON nhưng sai tập mã giá lệch, và ứng dụng chưa có đơn hoặc thư mới. Cả hai ca B2B không gặp 429 hoặc timeout. [Điểm tiến độ 0.76.0](../../.harness-runs/local/web-v076-recovery/score-progress.json) · [Trajectory B2B s0101](../../.harness-runs/local/web-v076-recovery/jobs/public/d5.don-hang-b2b.s0101__8QXie2y/agent/trajectory.json)

0.79.0 kế thừa các kiểm tra của 0.77.0 và 0.78.0, lập chỉ mục sớm PDF trong lô thư theo ngày khi còn đủ ngân sách cho việc đọc và ghi. Chỉ mục giữ tối đa sáu trang mỗi tệp và báo phần vượt giới hạn. Prompt hướng dẫn nối tên gốc từ lô thư và dùng Python thuần để tạo JSON. **182 kiểm thử harness và 43 kiểm thử chấm local** đạt. Snapshot `443e3dbd220f8c24c228d0632fe2eee27b47e00bd7b8893d517ea5ed08cc11db` thay 0.78.0 trước khi chạy Harbor. Job kế tiếp chọn các ca chưa đạt trên 0.76.0 và biến thể bảo hành đi qua lô URL lớn. Khi tất cả ca chọn đạt, job xác minh chạy các task còn thiếu với cùng mã và tùy chọn rồi gộp đủ 18 task qua `--latest-completed`. Một ca hồi quy ngoài Goal đã đạt trước đây, kiểm kê `d1.dieu-chinh-ton-kho.s0105`, dùng `submit_form` nhiều lần trên dịch vụ thật. Job hồi quy được xếp sau khi bộ điểm nội bộ đạt đủ phạm vi để kiểm việc gửi và đọc lại ở luồng dùng chung. [Lệnh chạy 0.79.0](../../.harness-runs/local/launch-web-v079-focused.sh) · [Lệnh xác minh](../../.harness-runs/local/launch-web-v079-verification.sh) · [Điểm kiểm kê tham chiếu](../../.harness-runs/local/inventory-v024-final/score.json)

Fixture Docker đọc 22 PDF nguồn của lô thư B2B trong thư mục gắn chỉ đọc. Chỉ mục 0.79.0 có đủ **82 trang** và nhận diện dòng có dấu trong 21 tệp, dùng 41,4 giây với giới hạn 2 CPU. Fixture không gọi model và không cần artifact trạng thái ứng dụng. [Lệnh fixture PDF](../../.harness-runs/local/fixture-web-v079-mail-pdfs.sh)

Bảo hành `s0101` trên 0.76.0 tải đủ 25 PDF, xác định dòng serial được chọn và đọc được trang chứng từ theo lô. Hai script tính hạn ở cuối trial dừng vì container thiếu `dateutil` và vì ngày giao vẫn là chuỗi. Sau 387,7 giây, 32 yêu cầu và 153,6 giây chờ hạn mức, trial chưa ghi báo cáo và chưa lưu thay đổi. 0.80.0 bổ sung hàm Python thư viện chuẩn để đọc ngày theo định dạng hiển thị, cộng tháng và chặn ngày vượt cuối tháng. Fixture kiểm tháng nhuận, năm thường, chuyển năm, tháng âm và đầu vào sai. **183 kiểm thử harness** đạt. Snapshot `008b03b46e5ab12d29dee64a6a193368cc59d4261fbdd5c927aef4bba6e179f8` thay 0.79.0 trước khi job bắt đầu. Tiêu chí chọn ca chạy lại và xác minh đủ 18 task giữ theo các script 0.80.0. [Trajectory bảo hành s0101](../../.harness-runs/local/web-v076-recovery/jobs/public/d5.tra-cuu-bao-hanh.s0101__4k6WGuE/agent/trajectory.json) · [Lệnh chạy 0.80.0](../../.harness-runs/local/launch-web-v080-focused.sh) · [Lệnh xác minh 0.80.0](../../.harness-runs/local/launch-web-v080-verification.sh)

Các lượt 0.76.0 chạy `max_turns=32`; B2B `s0101` và bảo hành `s0101` dừng ở giới hạn lượt trong khi vẫn còn thời gian của pha agent. Lượt 0.80.0 thử `--ak max_turns=40` với `-n 1`, giữ cấu hình model, timeout theo yêu cầu và deadline 600 giây. Job xác minh và hồi quy dùng cùng tùy chọn nếu được kích hoạt. Điểm của các mốc trước dùng để chọn ca và phân tích nguyên nhân. [Điểm tiến độ 0.76.0](../../.harness-runs/local/web-v076-recovery/score-progress.json)

Job 0.76.0 chấm đủ năm trial và đạt **1/5** sau 30 phút 44 giây ở `-n 1`. Có 135 yêu cầu, 3.092.270 token, 786,3 giây chờ hạn mức, 0 lỗi 429, 0 timeout API và 0 retry. V Swift dùng 46 yêu cầu và 992.889 token, V Flash dùng 59 yêu cầu và 1.414.293 token, V Pro dùng 30 yêu cầu và 685.088 token. Lượt giảm giá `s0105` kết thúc sau 372,3 giây ở giới hạn 32 lượt. Agent dùng sai số tiền hàng đủ điều kiện ở một mục, lưu được JSON và chưa POST. Mốc này chưa kiểm được bước xác nhận giảm giá trên ứng dụng. [Điểm 0.76.0](../../.harness-runs/local/web-v076-recovery/score.json) · [Trajectory giảm giá s0105](../../.harness-runs/local/web-v076-recovery/jobs/public/d6.ap-dung-ma-giam-gia.s0105__bub5RUg/agent/trajectory.json)

Job `web-v080-focused` đã khởi chạy bốn ca còn sai trên 0.76.0. Harbor ghi đúng checksum snapshot, V Swift ban đầu, V Pro bổ trợ và 40 lượt. Ca dự thầu từng đạt sẽ được kiểm lại cùng các task còn thiếu khi chạy xác minh toàn bộ Goal trên cùng mã và tùy chọn. [Lệnh chạy 0.80.0](../../.harness-runs/local/launch-web-v080-focused.sh)

B2B `s0100` trên 0.80.0 ghi đúng JSON và đạt 0 sau 239,1 giây. Agent biết có thư sau yêu cầu chỉ báo giá, nhưng kế hoạch vẫn chọn thư cũ và tạo thêm đơn. Script gửi thư còn tự đổi số trong kế hoạch sang dấu phẩy nhóm hàng nghìn. 0.81.0 kiểm thư gốc theo giờ nhận và địa chỉ từ dữ liệu hộp thư đã tải, khi đề chỉ rõ ngày nhận và yêu cầu trả lời thư mới nhất của khách. Kế hoạch trả lời thư cũ nhận mã thư đến sau để agent kiểm lại quyết định trước khi gửi. Prompt yêu cầu viết số tiền bằng chữ số liền nhau khi mẫu nhãn có đơn vị đ. Fixture dùng đồng thời bảng HTML, danh sách API, ngày khác phạm vi và người gửi khác. Fixture runtime xác minh kế hoạch bị từ chối trước khi lưu. Snapshot `d213779eee62096f7c9b8be3384baefd0929caa8d28819419d1e252cbba14514` chờ xong các trial 0.80.0. [Trajectory B2B s0100](../../.harness-runs/local/web-v080-focused/jobs/public/d5.don-hang-b2b.s0100__MLiRYXX/agent/trajectory.json) · [Điểm tiến độ 0.80.0](../../.harness-runs/local/web-v080-focused/score-progress.json) · [Lệnh chạy 0.81.0](../../.harness-runs/local/launch-web-v081-focused.sh)

B2B `s0101` trên 0.80.0 lập chỉ mục tự động đủ 22 PDF với 21 tệp có dòng đánh dấu. Một số script lọc theo tên chứng từ gốc trong khi khóa chỉ mục dùng tên tải tự sinh, nên bỏ qua các tệp liên quan. 0.82.0 giữ tên gốc hợp lệ cho tệp đính kèm trong lô lớn. Tệp trùng tên được cấp đường dẫn riêng và luôn giữ tên gốc trong metadata. Fixture kiểm cả tên sử dụng trong chỉ mục và dữ liệu của hai URL có cùng tên. **186 kiểm thử harness** đạt. Snapshot `48de6528da977ed505c0d139485745d4cf2cdc99e3517a818340574bbe28efec` thay 0.81.0 trước khi chạy Harbor. Job 0.82.0 giữ tùy chọn 40 lượt, chọn các ca chưa đạt của 0.80.0 và hai ca có lô tệp lớn. [Trajectory B2B s0101](../../.harness-runs/local/web-v080-focused/jobs/public/d5.don-hang-b2b.s0101__UYi63Vp/agent/trajectory.json) · [Lệnh chạy 0.82.0](../../.harness-runs/local/launch-web-v082-focused.sh) · [Lệnh xác minh 0.82.0](../../.harness-runs/local/launch-web-v082-verification.sh)

Harbor đo 627,0 giây cho pha agent của B2B `s0101` trên 0.80.0. Trial dừng ở ngân sách gateway sau 32 yêu cầu, chưa lưu đầu ra. Ở yêu cầu cuối, thời gian thực đã trôi qua khoảng 579 giây trong khi số giây còn lại tính bằng đồng hồ nội bộ là 66 ở thời điểm trước yêu cầu. 0.83.0 dùng hạn theo đồng hồ nào đến trước, cập nhật thời hạn của pha agent khi đang chờ và sau khi nhận cấp hạn mức. Trajectory ghi thêm thời gian thực. Fixture mô phỏng đồng hồ thực đi trước, xác nhận việc chờ bị hủy và đồng hồ lùi không kéo dài hạn. **187 kiểm thử harness** đạt. Snapshot `f62b2c497cd2667f806f37911f8cae282443f0e60c667d354c44aacfc97778ee` thay 0.82.0 trước khi chạy Harbor. Kiểm tra giới hạn 600 giây theo số liệu Harbor vẫn thuộc vòng xác minh. [Kết quả trial B2B s0101](../../.harness-runs/local/web-v080-focused/jobs/public/d5.don-hang-b2b.s0101__UYi63Vp/result.json) · [Lệnh chạy 0.83.0](../../.harness-runs/local/launch-web-v083-focused.sh) · [Lệnh xác minh 0.83.0](../../.harness-runs/local/launch-web-v083-verification.sh)

Bảo hành `s0101` trên 0.80.0 lập được báo cáo cho 25 yêu cầu, còn sai kết quả do cách ghép và tính dữ liệu. Agent mở lại form đóng ticket nhiều lần dù đã có URL form gửi thư từ hộp thư ở đầu trajectory. Trial hết ngân sách gateway trước POST sau 628,7 giây theo Harbor, với 36 yêu cầu và 357,7 giây chờ hạn mức. 0.84.0 nhắc lại các mẫu form POST đã quan sát theo nhóm trường, gồm các thao tác cùng action URL và khác form. Fixture kiểm việc giữ riêng form ticket và form thư, gộp các form ticket cùng cấu trúc và bỏ giá trị trường ẩn khỏi phần nhắc. **188 kiểm thử harness** đạt. Snapshot `619aabc516e18d1345c8c5c270cb06c91c0259053dc44131ee95a49c4d9feccb` kế thừa giới hạn thời gian của 0.83.0 và thay mốc đó trước lượt Harbor. [Trajectory bảo hành s0101](../../.harness-runs/local/web-v080-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__YXmjoWr/agent/trajectory.json) · [Lệnh chạy 0.84.0](../../.harness-runs/local/launch-web-v084-focused.sh) · [Lệnh xác minh 0.84.0](../../.harness-runs/local/launch-web-v084-verification.sh)

0.80.0 kết thúc với **0/4 task đạt 1** sau 34 phút 11 giây, ở `-n 1`. Tổng 128 yêu cầu, 3.055.947 token và 1.029,5 giây chờ hạn mức. Có 1 retry gateway, 0 lỗi 429 và 0 timeout API. V Swift dùng 48 yêu cầu và 1.084.164 token, V Flash dùng 55 yêu cầu và 1.391.988 token, V Pro dùng 25 yêu cầu và 579.795 token. Giảm giá `s0105` xác nhận hợp lệ và lưu đúng hai khoản, với 40 yêu cầu trong 460,5 giây. JSON và diff cùng chỉ ra một trường hợp còn thiếu. Job `web-v084-focused` khởi chạy lại bốn ca bằng snapshot 0.84.0, cùng `-n 1` và 40 lượt. [Điểm 0.80.0](../../.harness-runs/local/web-v080-focused/score.json) · [Trajectory giảm giá s0105](../../.harness-runs/local/web-v080-focused/jobs/public/d6.ap-dung-ma-giam-gia.s0105__W8Q5NLm/agent/trajectory.json) · [Snapshot job 0.84.0](../../.harness-runs/local/web-v084-focused/agent-source.sha256)

B2B `s0100` đạt **1 điểm** trên 0.84.0 sau 251,3 giây, với 20 yêu cầu, 435.999 token và 93,7 giây chờ hạn mức. Agent dùng thư mới nhất để xác định một khách chỉ cần báo tổng tiền, lưu đúng một đơn và hai dòng hàng, rồi gửi hai thư theo kế hoạch. Rubric xác nhận trạng thái, JSON và workbook nguồn. Lượt B2B `s0101` cũng xác nhận đọc trước 29 thư, lập chỉ mục đủ 22 PDF và giữ tên gốc của tệp đã tải. [Điểm tiến độ 0.84.0](../../.harness-runs/local/web-v084-focused/score-progress.json) · [Trajectory B2B s0100](../../.harness-runs/local/web-v084-focused/jobs/public/d5.don-hang-b2b.s0100__G4Aad4F/agent/trajectory.json) · [Trajectory B2B s0101](../../.harness-runs/local/web-v084-focused/jobs/public/d5.don-hang-b2b.s0101__JtVgB5Z/agent/trajectory.json)

0.85.0 rút ngắn các lệnh Python và shell cũ trong ngữ cảnh web, giữ nguyên ba script gần nhất cùng định danh lời gọi và kết quả công cụ. Trajectory vẫn ghi lệnh đầy đủ. Prompt hướng dẫn dùng công cụ PDF có sẵn sau khi lượt B2B trên 0.84.0 mất hai lần gọi để thử các thư viện PDF chưa được cài trong container. Phát lại chuỗi công cụ từ 0.80.0 cho thấy ước tính ngữ cảnh giảm từ 31.423 xuống 25.816 token ở B2B `s0101` và từ 51.831 xuống 30.639 token ở bảo hành `s0101`, với tham số ước tính giống nhau. **189 kiểm thử harness** đạt. Snapshot `ae69a12aa8cc142790bbf533a8ec970095d450cf57533ad76b3fa996516c3667` được xếp cho các ca còn sai nếu 0.84.0 chưa đạt hết. Số liệu phát lại chưa đại diện cho mức sử dụng hoặc điểm Harbor. [Fixture ngữ cảnh](../../.harness-runs/local/fixture-web-v085-context.py) · [Lệnh chạy 0.85.0](../../.harness-runs/local/launch-web-v085-focused.sh)

B2B `s0101` trên 0.84.0 dừng theo ngân sách gateway ở **580,1 giây** theo Harbor. Trajectory ghi 580,0 giây, 32 yêu cầu và 225,6 giây chờ hạn mức. Giới hạn 600 giây đã được xác nhận ở trial này. Agent vẫn mở lại workbook và ảnh nhiều lần, chưa ghi đơn, thư hoặc báo cáo nên đạt 0. [Kết quả trial B2B s0101](../../.harness-runs/local/web-v084-focused/jobs/public/d5.don-hang-b2b.s0101__JtVgB5Z/result.json) · [Điểm tiến độ 0.84.0](../../.harness-runs/local/web-v084-focused/score-progress.json)

Trong ca bảo hành 0.84.0, agent tìm `marked_pages` ở từng tài liệu trong tệp chỉ mục sau khi đã thấy trường đó trong phản hồi công cụ. Tệp lúc đó chỉ có `marked_rows` ở từng trang, khiến agent đọc ảnh thêm dù đã phát hiện dấu ở cả 25 PDF. 0.86.0 giữ `marked_pages` giống nhau trong phản hồi và tệp chỉ mục, kèm `marked_rows` ở vị trí cũ để các script hiện có vẫn đọc được. Fixture kiểm cả ba vị trí và trang nguồn. **189 kiểm thử harness** đạt. Snapshot `884cef4d425242490171ac23d29e5277fa5ad0843b3b9b85b198308a9d0c4ece` kế thừa rút gọn ngữ cảnh từ 0.85.0 và thay mốc đó trước khi chạy. [Trajectory bảo hành s0101](../../.harness-runs/local/web-v084-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__vGKxQqK/agent/trajectory.json) · [Lệnh chạy 0.86.0](../../.harness-runs/local/launch-web-v086-focused.sh) · [Lệnh xác minh 0.86.0](../../.harness-runs/local/launch-web-v086-verification.sh)

Bảo hành `s0101` trên 0.84.0 kết thúc ở 565,9 giây, trong giới hạn 600 giây. Script đã nhập hàm cộng tháng nhưng không trích được SKU từ một số trang chứng từ. Sau lỗi tra cứu, agent chuyển những mục thiếu SKU thành kết quả không đủ điều kiện. Không có JSON hợp lệ hoặc thay đổi ứng dụng. Trial đạt 0. Lượt sau cần đối chiếu SKU theo tiêu đề và hàng của bảng chứng từ cùng đường dẫn tệp từng trang. [Điểm tiến độ 0.84.0](../../.harness-runs/local/web-v084-focused/score-progress.json)

Job 0.84.0 chấm đủ bốn ca, đạt **1/4** sau 32 phút 29 giây với `-n 1`. Có 132 yêu cầu, 3.204.942 token, 791,2 giây chờ hạn mức và 0 lỗi 429, timeout API hoặc retry. V Swift dùng 45 yêu cầu và 1.040.866 token, V Flash dùng 58 yêu cầu và 1.435.643 token, V Pro dùng 29 yêu cầu và 728.433 token. Giảm giá `s0105` dùng 40 yêu cầu trong 451,8 giây, trả JSON gồm trạng thái tạm `TODO` và chưa gửi POST. [Điểm 0.84.0](../../.harness-runs/local/web-v084-focused/score.json) · [Trajectory giảm giá s0105](../../.harness-runs/local/web-v084-focused/jobs/public/d6.ap-dung-ma-giam-gia.s0105__QqrB2A7/agent/trajectory.json)

0.87.0 kiểm giá trị lựa chọn được khai báo trong mẫu JSON theo từng mục, với cùng lược đồ khi xây và kiểm tệp. Fixture thử lựa chọn đúng, trạng thái tạm, số dùng thay boolean và giá trị bắt buộc bị thiếu. **189 kiểm thử harness** đạt. Lệnh 0.86.0 kết thúc trước khi tạo job vì lỗi thư mục khi chuyển từ bước chờ sang chạy. 0.87.0 kế thừa hai thay đổi về ngữ cảnh và chỉ mục, khởi chạy trực tiếp ba ca chưa đạt. Snapshot `64b35b74dfcdd5c58499209940fd1137049eea34ef051f56c49c340254054a41`. [Lỗi khởi chạy 0.86.0](../../.harness-runs/local/web-v086-focused.run.stderr.log) · [Lệnh chạy 0.87.0](../../.harness-runs/local/launch-web-v087-focused.sh) · [Lệnh xác minh 0.87.0](../../.harness-runs/local/launch-web-v087-verification.sh)

0.88.0 lưu toàn bộ hàng của workbook đầu vào nhỏ vào một JSON tạm theo tên sheet. Agent có thể lấy tên cột và dữ liệu từ cùng tệp thay vì đọc lại từng sheet hoặc suy đoán vị trí cột. Việc xuất có giới hạn và chỉ trả tệp khi chứa toàn bộ workbook. Fixture kiểm workbook thiếu thông tin kích thước, ô trống, thứ tự hàng, và từ chối xuất một phần. Dùng reader này đọc các nguồn công khai đã xác nhận đủ 41 hàng qua năm sheet B2B và 52 hàng qua hai sheet bảo hành, đồng thời giữ đúng checksum đầu vào. **191 kiểm thử harness** đạt. Snapshot `e8f3c609d3400a39c38f33162f5bf1c7c8a9a5c3048188682cfd41251ed51fa6` chờ kết quả 0.87.0 để chọn ca chạy lại. [Lệnh chạy 0.88.0](../../.harness-runs/local/launch-web-v088-focused.sh) · [Lệnh xác minh 0.88.0](../../.harness-runs/local/launch-web-v088-verification.sh)

B2B `s0101` trên 0.87.0 tạo và lưu một đơn với một dòng đúng, rồi dừng ở ngân sách gateway sau 580,1 giây. Tool đã trả form thêm dòng khi tạo đơn, nhưng lời gọi tiếp theo bị từ chối vì URL trang mới chưa được ghi nhận. 0.89.0 ghi nhận form cùng origin từ phản hồi POST để cho phép bước tiếp theo dùng lại trang và phiên. Fixture chạy chuỗi tạo bản ghi, dùng form trả về để thêm dòng, và kiểm phản hồi khác origin. **192 kiểm thử harness** đạt. Snapshot `74f8d20fbea361268a66e4e9d95c420a7e7f8eafa67ec253ab36b652be09594e` kế thừa workbook snapshot và thay 0.88.0 trước job Harbor. [Trajectory B2B s0101](../../.harness-runs/local/web-v087-focused/jobs/public/d5.don-hang-b2b.s0101__eCqGsyg/agent/trajectory.json) · [Điểm tiến độ 0.87.0](../../.harness-runs/local/web-v087-focused/score-progress.json) · [Lệnh chạy 0.89.0](../../.harness-runs/local/launch-web-v089-focused.sh) · [Lệnh xác minh 0.89.0](../../.harness-runs/local/launch-web-v089-verification.sh)

Bảo hành `s0101` trên 0.87.0 xác nhận đọc được `marked_pages` từ tệp chỉ mục, nhưng script tự trích sai ngày giao và trạng thái từ phần văn bản gộp. Trial ghi báo cáo sai, chưa cập nhật ứng dụng và đạt 0 sau 528,5 giây. 0.90.0 lưu các cặp nhãn và giá trị trong danh sách HTML `dt/dd` ở từng trang và trong chỉ mục lô. Với ô chọn, giá trị đã lưu đứng riêng khỏi chú giải. Fixture đọc trực tiếp một chứng từ qua HTTP trong container cách ly và xác nhận ngày giao, giá trị đang chọn cùng bảng vật tư. **193 kiểm thử harness** đạt. Snapshot `2855e89fb68dfd22fc7fb82a497bed135803e7bf718b9cbf3b2cc8178f373ec5` thay 0.89.0 trước job. [Trajectory bảo hành s0101](../../.harness-runs/local/web-v087-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__FZ6Y9eo/agent/trajectory.json) · [Fixture HTML](../../.harness-runs/local/fixture-web-warranty-html.sh) · [Lệnh chạy 0.90.0](../../.harness-runs/local/launch-web-v090-focused.sh) · [Lệnh xác minh 0.90.0](../../.harness-runs/local/launch-web-v090-verification.sh)

Giảm giá `s0105` trên 0.87.0 đọc được ngày hiệu lực nhưng kế hoạch dùng một ngày bắt đầu khác với trang mã. 0.91.0 kế thừa định dạng cặp nhãn và giá trị của 0.90.0, rồi trích thêm các đoạn HTML có nhiều cặp phân cách bằng dấu chấm giữa. Fixture ứng dụng kiểm trực tiếp ngày hiệu lực, mức tối thiểu, số lượt và trạng thái dùng chung. Fixture bảo hành vẫn đạt. **194 kiểm thử harness** đạt. Snapshot `dff5e52157f1c8693986861d7936a4d96aac7d1433e57a322eb2c1c7c5564796` thay 0.90.0 trước job Harbor. [Trajectory giảm giá s0105](../../.harness-runs/local/web-v087-focused/jobs/public/d6.ap-dung-ma-giam-gia.s0105__8zN5hX3/agent/trajectory.json) · [Fixture điều kiện mã](../../.harness-runs/local/fixture-web-policy-html.sh) · [Lệnh chạy 0.91.0](../../.harness-runs/local/launch-web-v091-focused.sh) · [Lệnh xác minh 0.91.0](../../.harness-runs/local/launch-web-v091-verification.sh)

Ở dự thầu `s0104` trên 0.59.0, lượt xử lý chuyển từ V Pro quan sát ảnh sang V Swift sao chép tệp và sang V Flash tạo báo cáo, soạn thư. Nếu snapshot 0.66.0 vẫn sai ở task này sau các sửa chữa công cụ, lượt đối chứng đã xếp sẽ thử giả thuyết chuyển model làm mất chi tiết đã đọc. Ba lượt chạy riêng theo thứ tự V Flash, V Swift và V Pro dùng chung snapshot, `-n 1`, `max_turns=32`, rubric và ground truth. Các kết quả trước dùng model phối hợp và snapshot khác nên chưa thể dùng làm đối chứng. Nếu cấu hình hiện tại đạt 1 ở task đại diện, ưu tiên đo các task còn thiếu. [Trajectory quá trình chuyển model](../../.harness-runs/local/web-v059-diagnosis/jobs/public/d5.ho-so-du-thau.s0104__GxPzeFR/agent/trajectory.json)

Mã agent thay đổi ở `minimal_harness.py`, `web_reader.py`, `tool_runtime.py`, `container_reader.py` và `file_tools.py` trong `src/personal_harness/`. Các thay đổi bộ chấm ở `local_eval/web.py`, `scoring.py` và `track2`. Các fixture nằm trong `local_eval/test_web.py`, `local_eval/test_cli.py`, `tests/test_agent_runtime.py`, `tests/test_document_reader.py` và `tests/test_web_reader.py`.

Job 0.87.0 đạt **0/3** với `-n 1`, `max_turns=40` và cấu hình Swift + Pro. Tổng cộng 94 yêu cầu, 2.278.006 token và 720,7 giây chờ hạn mức. Cả ba trial đều dưới 600 giây và không gặp 429, timeout request hay retry gateway. B2B `s0101` dùng 27 yêu cầu trong 580,1 giây. Bảo hành `s0101` dùng 40 yêu cầu trong 528,5 giây. Giảm giá `s0105` dùng 27 yêu cầu trong 287,0 giây, đã lưu hai lượt áp dụng nhưng cả hai thay đổi sai theo rubric và JSON sai ở bốn mục. Job 0.91.0 chạy lại đúng ba ca đó trên cùng ground truth và rubric. [Điểm 0.87.0](../../.harness-runs/local/web-v087-focused/score.json)

Trong ca B2B `s0101` trên 0.91.0, hai lần gọi `read_web_rows` dùng nhầm chỉ mục lô làm trang chứa bảng. 0.92.0 hướng dẫn nạp chỉ mục bằng `json.load` và lưu từng mục chỉ mục trên một dòng để đọc theo dòng được. Khi chỉ mục lô đã bao phủ đủ phạm vi, ngữ cảnh model giữ trang nguồn và một trang chi tiết mẫu. Tệp chỉ mục và trajectory giữ đủ 29 trang đã đọc. Phát lại dữ liệu chuẩn bị của trial này giảm phần xem trước từ 17.151 còn 6.578 byte UTF-8, tương đương khoảng 4.229 token theo bộ ước tính hạn mức. Hai phép đo này thuộc fixture. **195 kiểm thử harness và 43 kiểm thử chấm local** đạt. Snapshot 0.92.0 là `4180a62098d724f8cc36c8e3f4d740cee23145da3e5c91ae03432bdb6312b594`. [Trajectory B2B 0.91.0](../../.harness-runs/local/web-v091-focused/jobs/public/d5.don-hang-b2b.s0101__Cb3n8V8/agent/trajectory.json)

B2B `s0101` trên 0.91.0 kết thúc ở **586,3 giây** theo Harbor. Trong 34 yêu cầu và 897.799 token, hai phản hồi gần cuối chạm giới hạn sinh token khi chưa gọi được công cụ. Lời gọi cuối hết thời gian chờ, tạo `run_error` khi báo cáo còn thiếu. Quota chiếm 252,7 giây, không có 429 hay retry. 0.93.0 kế thừa 0.92.0 và giữ chế độ thực thi tắt suy luận đến hết lượt nếu phản hồi bị cắt trong tác vụ cập nhật web gần hạn. Khi đã quan sát ứng dụng, timeout cuối giữ trajectory và trả điều khiển cho Harbor thu trạng thái để chấm. Fixture tái hiện thứ tự phản hồi bị cắt, một bước công cụ và timeout khi báo cáo còn thiếu. **196 kiểm thử harness** đạt. Snapshot `7972e1b1926e6cf433efee213b11074d9f094b53e12f59c55b319c376d12b546` được kế thừa trong bản sau trước khi chạy Harbor. [Điểm tiến độ 0.91.0](../../.harness-runs/local/web-v091-focused/score-progress.json) · [Kết quả trial](../../.harness-runs/local/web-v091-focused/jobs/public/d5.don-hang-b2b.s0101__Cb3n8V8/result.json)

Bảo hành `s0101` trên 0.91.0 đạt 0 sau **582,3 giây**, 34 yêu cầu, 891.330 token và 250,9 giây chờ hạn mức. Agent đóng đủ 25 phiếu nhưng chưa có thư đi, JSON sai 12 hạn và 7 trạng thái. Form đã từ chối mã trạng thái ngoài danh sách, rồi khóa chống gửi trùng chặn lần thử đổi payload trên cùng mã thao tác. 0.94.0 kiểm trường chọn theo các giá trị bật của form vừa đọc, trước khi gửi hoặc giữ khóa POST. Fixture HTTP trong container cách ly xác nhận giá trị sai bị chặn, sau đó giá trị hợp lệ lưu được trên cùng mã thao tác. **197 kiểm thử harness** đạt. Snapshot `dc5b3832252f6689a8f0d216787b8e01e0f21e4ba00a0f1792a560fa365fb865` được kế thừa trong bản sau trước khi chạy Harbor. [Trajectory bảo hành 0.91.0](../../.harness-runs/local/web-v091-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__E4cFHkB/agent/trajectory.json) · [Fixture kiểm form](../../.harness-runs/local/fixture-web-select-retry.sh)

Đối chiếu 25 chứng từ đọc qua giao diện ứng dụng trong container fixture với bảng chép vào script của trial bảo hành phát hiện **14 ngày giao và 2 SKU khác nhau**. Tính lại trực tiếp từ cấu trúc trang đã lưu và workbook nguồn cho **24/25 mục JSON** khớp bản tham chiếu cũ. 0.95.0 thêm `load_web_batch` để đọc nội dung đầy đủ theo URL từ chỉ mục lô đã lưu, bao gồm các trang từng bị lược phần xem trước. Fixture kiểm các trang có bảng, một lượt đọc lỗi, và đường gọi từ `build_json`. **197 kiểm thử harness** đạt. Snapshot `0c2e91250d2c5751aff1a1ff4bf7a8574903140ba0c73e0f1c456a06083be9fc` được xếp chạy ca chưa đạt sau 0.91.0. [Fixture đọc chứng từ](../../.harness-runs/local/fixture-web-warranty-compare-orders.sh) · [Lệnh đối chiếu JSON](../../.harness-runs/local/fixture-web-warranty-calculate.py) · [Lệnh chạy 0.95.0](../../.harness-runs/local/launch-web-v095-focused.sh)

Mục còn khác trong bản cũ là bảo hành `YC-722`. Chứng từ đã giao ngày 03/01/2025, SKU có hạn 18 tháng và tem trang 4 chỉ đúng số serial có hai đợt sửa chính hãng trong workbook. Hai khoảng 03–13/04/2025 và 09–27/04/2025 hợp nhất thành 24 ngày theo chính sách bổ sung. Hạn tính từ nguồn là **27/07/2026**, trạng thái `CON_HAN` tại 13/07/2026. Ground truth cũ ghi **03/07/2026**, trạng thái `HET_HAN`. [Tem nguồn](../../.harness-runs/local/fixture-web-warranty-source-row-p4.png) · [Chính sách nguồn](../../.harness-runs/local/fixture-web-warranty-policy-full.png) · [Answer tham chiếu cũ](../../ground-truth/public/job/d5.tra-cuu-bao-hanh.s0101__ypja4v8/artifacts/app/output/answer.json)

Theo xác nhận của người dùng, hai sửa đổi của gói 100 trong bản sao `ground-truth/public-web-100` áp dụng cho báo cáo `YC-722` và nội dung thư trả lời `M-722`. Manifest mới `afd269d4fa82de053eeb12ec9ba22966f58f8b6d9f099afaa1ec40383c5fdac2` có đúng hai checksum artifact đổi. Bộ chấm giữ rubric cũ. Chấm lại tham chiếu đạt **18/18**, baseline 0.51.0 vẫn **7/18**, và 0.91.0 đạt **0/3** với hai ca có điểm. Phép tính từ nguồn khớp đủ 25 mục JSON bảo hành theo bản tham chiếu này. Artifact có kết quả cũ của ca bảo hành đạt 0 khi chấm bằng bản 100. Kết quả tổng hợp cuối dùng `--ground-truth ground-truth/public-web-100` cho mọi lượt. [Lệnh tạo bản tham chiếu web](../../.harness-runs/local/materialize-web-100-reference.py) · [Điểm tham chiếu](../../.harness-runs/local/web-reference-verified-100/score.json) · [Baseline đã chấm lại](../../.harness-runs/local/web-v051-baseline-web-100/score.json) · [0.91.0 đã chấm lại](../../.harness-runs/local/web-v091-focused-web-100/score.json) · [Kiểm thử kết quả bảo hành cũ](../../.harness-runs/local/web-reference-100-rejects-old-warranty/score.json) · [Lệnh xác minh 0.95.0](../../.harness-runs/local/launch-web-v095-verification-100.sh)

Giảm giá `s0105` trên 0.91.0 chỉ còn sai một yêu cầu. Bảng của đơn nguồn có cả ba dòng thuộc cùng nhóm bị loại trừ, nhưng kế hoạch đã trừ một dòng rồi áp mã. Vì vậy kết quả có hai khoản giảm đúng và một khoản ngoài phạm vi. 0.95.0 cung cấp đường đọc đủ hàng đã lưu cho script, dùng chung với ca bảo hành. Trial 0.91.0 dùng 38 yêu cầu trong 580,1 giây, 952.823 token và 251,2 giây chờ hạn mức. Tổng job ba ca là 106 yêu cầu, 2.741.952 token và 754,8 giây chờ hạn mức, với một timeout và 0 lỗi 429. [Trajectory giảm giá 0.91.0](../../.harness-runs/local/web-v091-focused/jobs/public/d6.ap-dung-ma-giam-gia.s0105__UJYQhDS/agent/trajectory.json)

B2B `s0101` trên 0.95.0 dừng theo ngân sách gateway sau **584,9 giây**, 39 yêu cầu gồm hai timeout, và 281,5 giây chờ hạn mức. Agent vẫn đọc PDF, thư và workbook ở cuối trial. Ứng dụng không có đơn hoặc thư mới và báo cáo chưa được ghi. 0.96.0 tạo chỉ mục gộp cho các lô thư có nhiều PDF khi công cụ đã lập chỉ mục, ghép tệp theo đường dẫn lưu và ánh xạ bản trùng. Mỗi tệp giữ số trang, văn bản và dòng được đánh dấu để script có thể lọc toàn lô. Fixture kiểm nhiều thư có tên đính kèm giống nhau, tệp tải lỗi và đường đi từ lần đọc hộp thư đầu tiên. **198 kiểm thử harness** đạt. Snapshot `2eab99de9282a0473673e7dafcb7516813b29bea6830694e5defad0eee7839d5` được kế thừa trong 0.97.0 trước khi chạy Harbor. [Trajectory B2B 0.95.0](../../.harness-runs/local/web-v095-focused/jobs/public/d5.don-hang-b2b.s0101__Rk3Bg8o/agent/trajectory.json)

Ca bảo hành 0.95.0 dùng `load_web_batch` để đọc trường và hàng từ chứng từ. Một script lại đọc hàng snapshot Excel theo kiểu đối tượng, làm rỗng bảng tra cứu số tháng, rồi một bước tạo báo cáo rỗng vẫn qua kiểm khóa ngoài. 0.97.0 nêu rõ hàng của snapshot là mảng, kiểm cấu trúc và giá trị enum của các mục trong bảng lồng nhau, và ghi số mục để agent đối chiếu phạm vi khi báo cáo rỗng. Fixture kiểm bảng lồng có một mục, bảng rỗng, mã sai tiền tố và giá trị sai kiểu. **198 kiểm thử harness** đạt. Snapshot `6e405b7151bc32d9c48de718946715c8a50d93a4f42826264abcec99cc04551f` được kế thừa trong 0.98.0 trước khi chạy Harbor. [Trajectory bảo hành 0.95.0](../../.harness-runs/local/web-v095-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__wJHkMmw/agent/trajectory.json)

Bảo hành 0.95.0 hết giới hạn 40 lượt sau **542,7 giây**, 980.234 token và 273,7 giây chờ hạn mức. Báo cáo cuối có 25 mã nhưng chỉ 7 mục khớp đầy đủ bản 100. Một script suy tên PDF từ số thư và không nối được serial với lịch sử sửa. Ca này chưa gửi thư hoặc đóng phiếu. 0.98.0 ghép chỉ mục trang và PDF cả khi agent tải thư rồi gọi `index_pdfs` trong các lượt sau. Tool giữ tên tệp tải thật và trả đường dẫn tới bản ghép. Fixture kiểm lần lập chỉ mục trên thư mục sai rồi lập lại trên thư mục tải đúng. **198 kiểm thử harness** đạt. Snapshot `54346f2f748865e2efe4c7957eec818d3df52ffbe27bc4e32edc87dcf7d38379` tiếp tục dùng `-n 1`. Giới hạn tùy chọn tăng từ 40 lên 48 lượt để tận dụng phần thời gian còn lại sau khi một trial hết lượt. Ngân sách wall-clock mỗi trial vẫn 600 giây. [Điểm tiến độ 0.95.0](../../.harness-runs/local/web-v095-focused/score-progress.json) · [Lệnh chạy 0.98.0](../../.harness-runs/local/launch-web-v098-focused.sh) · [Lệnh xác minh 0.98.0](../../.harness-runs/local/launch-web-v098-verification.sh)

Giảm giá `s0105` đạt **1** trên 0.95.0 sau **542,2 giây**. Báo cáo khớp cả năm mục và trạng thái lưu khớp ba lần áp mã. Agent có 40 yêu cầu, 982.641 token, 303,8 giây chờ hạn mức và không gặp 429 hoặc timeout. Job 0.95.0 đạt **1/3** theo bản tham chiếu 100. Tổng ba trial có 119 yêu cầu, 2.864.376 token, 859,0 giây chờ hạn mức và hai timeout có retry. 0.98.0 tập trung vào hai ca còn lỗi trước lượt kiểm tra toàn nhóm. [Điểm 0.95.0 trên tham chiếu 100](../../.harness-runs/local/web-v095-focused-web-100/score.json) · [Trajectory giảm giá 0.95.0](../../.harness-runs/local/web-v095-focused/jobs/public/d6.ap-dung-ma-giam-gia.s0105__EH8QxfA/agent/trajectory.json)

Ca B2B trên 0.98.0 đã tạo chỉ mục gộp **29 thư và 22 tệp PDF**. Khi agent gọi lại cùng trang, cùng cột và cùng ngày, tool tạo một lô mới. Agent dùng chỉ mục mới cho ba bước tiếp theo nên chưa dùng bản đã ghép PDF. 0.99.0 tái sử dụng kết quả đã tải khi thông số đọc trùng và phiên chưa thực thi thao tác có thể sửa dữ liệu. Tool trả lại cả chỉ mục đính kèm để script tiếp tục từ nguồn đã có. Fixture kiểm lần gọi trùng, không tải lô thứ hai và giữ đường dẫn chỉ mục gộp. **198 kiểm thử harness** đạt. Snapshot `17a8ef53685c1a752ba245a7eb4ce5a6c3759eac246c13c1c79abb1d722b3bb0` được kế thừa trong 0.101.0 trước khi chạy Harbor. [Trajectory B2B 0.98.0](../../.harness-runs/local/web-v098-focused/jobs/public/d5.don-hang-b2b.s0101__KrFwNHX/agent/trajectory.json)

B2B 0.98.0 đạt 0 sau **580,1 giây**, 31 yêu cầu và 312,3 giây chờ hạn mức. Trial dành các lượt cuối để mở lại PDF và ảnh thông báo. Báo cáo sai danh sách lệch giá và chưa có đơn hay thư được lưu. 0.100.0 bổ sung OCR tối đa bốn ảnh đính kèm đã tải cùng lô PDF khi OCR đã sẵn sàng và còn ngân sách. Kết quả OCR gắn vào đúng tệp theo đường dẫn lưu. Fixture xác nhận tệp ảnh, PDF trùng và tệp tải lỗi giữ đúng ánh xạ. [Điểm tiến độ 0.98.0](../../.harness-runs/local/web-v098-focused/score-progress.json)

Trong ca bảo hành 0.98.0, `apt-get update` và `apt-get install` hết thời gian chờ, khiến agent phải mở từng ảnh PDF. 0.101.0 dùng vị trí dấu chọn và dấu chéo trên ảnh để tìm trang, rồi ghép các dòng có dấu thành khung đọc bằng model. Chỉ mục giữ tên tệp và số trang. Fixture container tắt mạng tìm đúng trang có dấu ở **25/25 PDF** và kiểm hai lô đầu qua `next_start`. **199 kiểm thử harness và 43 kiểm thử chấm local** đạt. Snapshot `2f1b75c68b8d0a9fda81d51a9ca57a67be2bfc53af34d2f7bd57468e12d670d6` kế thừa 0.99.0 và 0.100.0 để chạy tiếp các ca lỗi trong phạm vi web. [Trajectory lỗi OCR 0.98.0](../../.harness-runs/local/web-v098-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__LPWH4Vb/agent/trajectory.json) · [Fixture tắt mạng](../../.harness-runs/local/fixture-web-warranty-visual-fallback.sh) · [Lệnh chạy 0.101.0](../../.harness-runs/local/launch-web-v101-focused.sh)

0.98.0 đạt **0/2**. Bảo hành còn thiếu báo cáo và cả 25 cặp gửi thư, đóng phiếu khi dừng theo ngân sách gateway sau 580,1 giây. Hai trial dùng 71 yêu cầu, 1.788.856 token và 561,9 giây chờ hạn mức, với 0 lỗi 429, 0 timeout request và 0 retry. Tính theo lịch sử, 16/18 task đã có lượt đạt ở các snapshot khác nhau. Hai task chưa có lượt đạt là B2B và bảo hành `s0101`. Điểm toàn nhóm trên một snapshot vẫn đang chờ xác minh. [Điểm 0.98.0](../../.harness-runs/local/web-v098-focused/score.json)

B2B trên 0.101.0 gọi lại đúng bộ lọc thư đã nạp sau hai lệnh đọc bằng shell. Cache bị xóa ở cả lệnh chỉ đọc. 0.102.0 giữ lô tệp khi chỉ thăm dò và xóa khi phát hiện yêu cầu ghi. Fixture kiểm đọc bằng shell trước lần gọi lại và xác nhận cùng chỉ mục PDF, OCR ảnh và số lần gọi container. Chỉ mục chuẩn bị cũng trả số PDF có thể đọc bằng ảnh khi OCR lỗi. **199 kiểm thử harness** đạt. Snapshot `93977b73129b43e9830a57bfc3960d1fd75112226cb9d3f3ba5a57c3288bd138` được kế thừa trong 0.103.0 trước khi chạy Harbor. [Trajectory B2B 0.101.0](../../.harness-runs/local/web-v101-focused/jobs/public/d5.don-hang-b2b.s0101__t4rSUFL/agent/trajectory.json)

Cùng trial, agent gọi OCR trên tệp CSV đính kèm rồi mới chuyển sang đọc bảng. 0.103.0 giữ các hàng từ CSV và TSV UTF-8 nhỏ trong chỉ mục đính kèm, cùng tên và đường dẫn tệp nguồn. Fixture kiểm BOM, trường chứa dấu phân tách và từ chối đọc tệp nằm ngoài thư mục lô. Phụ lục phát hành được đọc đủ tám dòng dữ liệu, sáu cột. **199 kiểm thử harness** đạt. Snapshot `66c3fce5c524775992a391fe74b52cbc43c72a7b5fe71f1f778d882bafe56a7d` được kế thừa trong 0.104.0 trước khi chạy Harbor.

B2B 0.101.0 dựng được một phần kế hoạch nhưng chưa hoàn tất đối chiếu các thư và quy định trước khi dừng theo ngân sách gateway ở **580,0 giây**. Trial chưa tạo đơn, gửi thư hoặc ghi báo cáo. 0.104.0 ghép thư trong phạm vi với đúng hàng và liên kết đã lưu, rồi xếp theo thời điểm nhận trong từng địa chỉ gửi. Agent có thể đọc chuỗi thư cùng nội dung và tệp đính kèm từ một tệp. Fixture qua ứng dụng trong container tắt mạng xác nhận đủ **29 thư, 8 địa chỉ gửi**, và một chuỗi có 12 thư. **200 kiểm thử harness** đạt. Snapshot `a891573455a0ad0b2d97f5900842287d77085e58d0c104a6302a1e784fce895a` được kế thừa trong 0.105.0 trước khi chạy Harbor. [Fixture chuỗi thư](../../.harness-runs/local/fixture-web-sender-timeline.sh) · [Điểm tiến độ 0.101.0](../../.harness-runs/local/web-v101-focused/score-progress.json)

Bảo hành 0.101.0 tải đủ 25 PDF từ trang danh sách hộp thư và OCR đọc được các hàng có dấu ở cả 25 tệp. Tool chưa tạo chỉ mục cho lượt đọc một trang, làm thiếu dữ liệu nối từ hàng thư đến PDF. 0.105.0 tạo chỉ mục khi tải tệp từ một trang, ghi vị trí hàng chứa liên kết đính kèm và dùng vị trí đó ghép với mã thư. Fixture kiểm một tệp xuất hiện ở hai hàng, thư thiếu tệp và tiêu đề cột `Số thư`. Đọc ứng dụng trong fixture tắt mạng xác nhận khớp đủ 25 thư với tệp đính kèm. **201 kiểm thử harness** đạt. Snapshot `ceee9320e1b0e10525f489d9287131391176e149ae23f0e8c16f8dfc450f5a97` được kế thừa trong 0.106.0 trước khi chạy Harbor. [Trajectory bảo hành 0.101.0](../../.harness-runs/local/web-v101-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__SCNXq8A/agent/trajectory.json) · [Fixture tệp đính kèm từ danh sách](../../.harness-runs/local/fixture-web-listing-attachment-timeline.sh)

Trong chính trial bảo hành đó, bộ kiểm tra đầu ra của harness áp nhầm mẫu `"YYYY-MM-DD" | null` thành hai giá trị văn bản cố định và báo lỗi ở các ngày đã tính. 0.106.0 nhận diện mẫu ngày ISO, kiểm ngày hợp lệ theo lịch và cho phép `null` khi đề có liệt kê. Fixture dùng chung cho kiểm tệp và `build_json`, xác nhận nhận ngày nhuận hợp lệ và `null`, từ chối mẫu chữ, ngày sai và ngày sai định dạng. **201 kiểm thử harness** đạt. Snapshot `1c85ac6ae81d95c6e41aca8e019ea8c2eb5f0253121aa668e34bd91611deaaeb` được xếp chạy ca lỗi sau 0.101.0. [Lệnh chạy 0.106.0](../../.harness-runs/local/launch-web-v106-focused.sh) · [Lệnh xác minh 0.106.0](../../.harness-runs/local/launch-web-v106-verification.sh)

0.101.0 kết thúc **0/2** với 76 yêu cầu, 1.924.351 token và 493,1 giây chờ hạn mức. Cả hai trial mất khoảng 580 giây và không gặp 429, timeout request hay retry. Bảo hành lưu đủ 25 thư và đóng đúng 25 phiếu. Báo cáo khớp 22/25 mục. Script đã đọc được quy tắc thay mốc theo lần đổi, nhưng giữ ngày giao làm mốc ở ba mục có lần đổi. Ba thư cùng sai hạn và một thư dùng sai địa chỉ người nhận. 0.107.0 thêm hàm lịch dùng chung với mốc thay thế và các khoảng gia hạn do script chọn theo quy chế. Fixture kiểm mốc mới nhất, khoảng chồng lấn, cuối tháng và khoảng ngày sai. Chạy hàm qua dữ liệu nguồn của ca bảo hành cho kết quả khớp **25/25** mục báo cáo. Kết quả này kiểm phép tính trên host. **202 kiểm thử harness** đạt. Snapshot `af81882af395acfa955cd74918190d8c64b76d6ca6b687e851d55ba09b9ee5f1` được kế thừa trong 0.108.0 trước khi chạy Harbor. [Điểm 0.101.0](../../.harness-runs/local/web-v101-focused/score.json) · [Fixture phép tính lịch](../../.harness-runs/local/fixture-web-warranty-calculate.py)

B2B 0.106.0 dùng lại được lô nạp trước sau khi đọc bằng shell. Agent đọc được chỉ mục 29 thư có OCR của hai ảnh, một bảng CSV và các PDF. Tuy nhiên bốn lượt cuối vẫn dùng cùng một script để in từng thư từ trang HTML gộp. Trial đạt 0 sau **580,1 giây** và 39 yêu cầu, chưa ghi đơn, thư hay báo cáo. 0.108.0 giữ nguyên xuống dòng của khối HTML định dạng sẵn và đưa nội dung vào từng mục trong chuỗi thư. Fixture kiểm dấu xuống dòng, thẻ định dạng lồng và phần nằm trong form. Fixture ứng dụng xác nhận 29/29 thư có `body` trong chỉ mục. **202 kiểm thử harness** đạt. Snapshot `718842d605b350b9a059c3411b4c97b2351a473c520144306769863de9479f80` được kế thừa trong 0.110.0 trước khi chạy Harbor. [Điểm tiến độ 0.106.0](../../.harness-runs/local/web-v106-focused/score-progress.json) · [Fixture nội dung thư](../../.harness-runs/local/fixture-web-sender-timeline-with-body.sh)

Bảo hành 0.106.0 ghép đủ 25 PDF nhưng script đọc chỉ mục đính kèm như đối tượng JSON và sau đó tính kết quả thiếu liên kết tới thư. 0.109.0 trả mô tả cấu trúc mảng ngay trong kết quả tool. 0.110.0 lấy mã thư, địa chỉ gửi và thời điểm nhận từ các nhãn trên trang thư đã lưu, kể cả khi lô tải bắt đầu từ các trang chi tiết. Fixture đọc qua HTTP trong container tắt mạng xác nhận đủ 25 thư và tệp tương ứng. **202 kiểm thử harness** đạt. Snapshot `338e4b183dea08cc0ed912c9cee99574d77479b972fd46427d852ab24cd642ff` kế thừa các sửa đổi từ 0.107.0 đến 0.109.0 và được xếp chạy ca chưa đạt. [Trajectory bảo hành 0.106.0](../../.harness-runs/local/web-v106-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__9wtFj99/agent/trajectory.json) · [Fixture ghép trang thư](../../.harness-runs/local/fixture-web-detail-attachment-timeline.sh) · [Lệnh chạy 0.110.0](../../.harness-runs/local/launch-web-v110-focused.sh) · [Lệnh xác minh 0.110.0](../../.harness-runs/local/launch-web-v110-verification.sh)

0.106.0 kết thúc **0/2**. B2B dùng 39 yêu cầu và 915.758 token trong 580,1 giây. Bảo hành dùng 41 yêu cầu và 1.008.827 token trong 586,9 giây, với một timeout V Pro có retry. Tổng thời gian chờ hạn mức là 594,2 giây. Job có 0 lỗi 429. Bảo hành còn thiếu báo cáo, thư đi và thay đổi phiếu. 0.110.0 đã khởi chạy lại hai ca với tham chiếu 100, cùng cấu hình model và giới hạn lượt của 0.106.0. [Điểm 0.106.0](../../.harness-runs/local/web-v106-focused/score.json)

B2B trên 0.110.0 mất 582,7 giây với 38 yêu cầu và 288,5 giây chờ hạn mức, chưa tạo đơn, gửi thư hoặc ghi báo cáo. Chỉ mục OCR có đúng các dấu của một phiếu đặt hàng nhưng bỏ một phiếu có cả hai dòng đều được chọn. 0.111.0 nhận các ô có cùng kích thước và cột khi mọi dấu cùng loại. Fixture tắt mạng xác nhận đủ hai dấu chọn trên phiếu nguồn. 0.112.0 đưa dấu chọn và văn bản cùng hàng vào chỉ mục ảnh, để phân biệt các dòng cùng tên khách nhưng khác hiệu lực. Fixture ảnh phát hành xác nhận cả hai ảnh đều có một dấu chọn và một dấu chéo. Kiểm thử OCR ghép tọa độ và dữ liệu được giữ cùng tệp. **204 kiểm thử harness và 43 kiểm thử chấm local** đạt. Snapshot `3d953ded08a4439b1d09ff114f53f1e2ae7ee8660a074149d05de19bd6159f3b` được kế thừa trong 0.114.0 trước khi chạy Harbor. [Điểm tiến độ 0.110.0](../../.harness-runs/local/web-v110-focused/score-progress.json) · [Fixture dấu trên PDF](../../.harness-runs/local/fixture-web-order-all-selected.sh) · [Fixture dấu trên ảnh](../../.harness-runs/local/fixture-web-marked-image-native.sh)

Bảo hành 0.110.0 hai lần gọi `build_json` với `timeout_sec=2` và bị từ chối trước khi chạy. 0.113.0 khai báo và kiểm timeout tùy chọn từ 1 đến 90 giây cho công cụ ghi JSON. Khi không chỉ định, tool dùng 90 giây. 0.114.0 thay import Terminus2 bằng khai báo kết nối Chat Completions trực tiếp của Harbor. Một lần chạy unit test ngoài `track2 local` cho thấy import Terminus2 kéo theo thử tải bảng giá model của LiteLLM và hết thời gian chờ. Runner local đã đặt chế độ bảng giá cục bộ. Fixture mới kiểm gateway do Harbor cung cấp và xác nhận thiếu URL thì không có endpoint mặc định. **205 kiểm thử harness** đạt. Snapshot `7d5b75fd7d56ba55cf02baa68838f25a4c376ea3540c642c4faa92858f3b76de` kiểm lại các ca lỗi trên 0.110.0. [Trajectory bảo hành 0.110.0](../../.harness-runs/local/web-v110-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__v3GtKFs/agent/trajectory.json) · [Lệnh chạy 0.114.0](../../.harness-runs/local/launch-web-v114-focused.sh) · [Lệnh xác minh 0.114.0](../../.harness-runs/local/launch-web-v114-verification.sh)

0.110.0 kết thúc **0/2**. Hai trial dùng 76 yêu cầu, 1.796.943 token và 534,1 giây chờ hạn mức, với hai timeout request cuối và 0 lỗi 429. Bảo hành tạo được JSON tạm cho 25 yêu cầu nhưng chưa chuyển thành báo cáo đích hoặc lưu thay đổi ứng dụng. 0.115.0 giữ đường dẫn JSON do script báo đã lưu và nhắc dùng tệp đó trong pha ghi để kiểm cấu trúc rồi ghi báo cáo. Fixture kiểm lời nhắc ở lượt còn thiếu đầu ra. **206 kiểm thử harness** đạt. Snapshot `9067e8c2411f4650c3210e6e7b0978c1e0ab4937b4b2ff13d6d274112928e0b3` chỉ được chạy khi còn ca lỗi trên 0.114.0. [Điểm 0.110.0](../../.harness-runs/local/web-v110-focused/score.json) · [Lệnh chạy 0.115.0](../../.harness-runs/local/launch-web-v115-focused.sh)

Trong lượt B2B 0.114.0, agent hai lần truyền đường dẫn `pages-index.json` của lô đã nạp cho `read_web_rows` và nhận `unobserved_page`. 0.116.0 dùng lại lô khi đường dẫn khớp với chỉ mục đã quan sát. Chỉ số hàng chọn theo vị trí trong lô, được kiểm giới hạn và khử trùng trước khi trả kết quả. Kiểm thử xác nhận không thực hiện GET mới, từ chối vị trí ngoài phạm vi và vẫn dùng đường dẫn bảng nguồn cho lượt đọc trực tiếp. **207 kiểm thử harness và 43 kiểm thử chấm local** đạt. Snapshot `8675186593b08fcdd38717a3896cb3cad418f0008b34e09805c66bd1eeace4ad` kế thừa 0.115.0 và được gộp vào 0.117.0 trước khi chạy Harbor. [Trajectory B2B 0.114.0](../../.harness-runs/local/web-v114-focused/jobs/public/d5.don-hang-b2b.s0101__rNAGnse/agent/trajectory.json)

0.114.0 kết thúc ca B2B sau **583,5 giây** với 37 yêu cầu, 910.852 token, 309,8 giây chờ hạn mức, một timeout V Flash và 0 lỗi 429. Agent dùng các lượt cuối để đọc riêng các phụ lục kho và chưa ghi đơn, thư hoặc báo cáo. 0.117.0 tạo tệp JSONL theo người gửi và thời điểm nhận. Mỗi dòng nối mã thư, nội dung nguyên dòng, tệp nguồn, số trang và hàng có dấu hoặc dữ liệu CSV. Lượt đọc có thể xử lý cả lô trong một script và mở PDF nguồn cho các hàng còn thiếu. Fixture ứng dụng tắt mạng kiểm đủ **29 thư có nội dung và đúng tệp đính kèm**. Unit test kiểm giữ nguyên cả dấu chọn và dấu chéo kèm số trang, cùng dữ liệu CSV. **207 kiểm thử harness** đạt. Snapshot `ad9b2ca7a60f34f98c2798798a8ab4b9dfd80d20a7bc5bf3bf465e222bca7ef6` được gộp vào 0.118.0 trước khi chạy Harbor. [Điểm B2B 0.114.0](../../.harness-runs/local/web-v114-focused/score-progress.json) · [Fixture gộp thư](../../.harness-runs/local/fixture-web-mail-evidence.sh)

Bảo hành 0.114.0 đọc lô phiếu đã lưu như một đối tượng có khóa `pages` và phải quay lại kiểm lược đồ. Bản 0.118.0 khai báo chỉ mục là mảng JSON ngay trong kết quả công cụ. Khi chọn theo vị trí, công cụ bỏ các trang chưa lưu thành công để các chỉ số khớp với mảng đó. Bản này cũng nhận đường dẫn đích được mở ở chế độ ghi trong script thành công. Đây là trường hợp trên 0.110.0, khi script đã ghi kết quả tạm cho 25 phiếu nhưng chỉ in số lượng. Agent được nhắc kiểm JSON tạm, bọc đúng cấu trúc báo cáo và xác nhận các thao tác còn thiếu. Fixture kiểm lượt tải lỗi xen giữa các trang đã lưu và script mở cả JSON nguồn để đọc lẫn JSON kết quả để ghi. **207 kiểm thử harness** đạt. Snapshot `1358347e329fc7b3852406bd955c7babe69bf022eece4136f6799b90e0167424` được xếp chạy ca còn lỗi trên 0.114.0. [Trajectory bảo hành 0.114.0](../../.harness-runs/local/web-v114-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__nNAfuMw/agent/trajectory.json) · [Lệnh chạy 0.118.0](../../.harness-runs/local/launch-web-v118-focused.sh) · [Lệnh xác minh 0.118.0](../../.harness-runs/local/launch-web-v118-verification.sh)

0.114.0 kết thúc **0/2**. Bảo hành ghi báo cáo chứa 25 mục khớp hoàn toàn với gói 100 và một phiếu ngoài phạm vi. Artifact sau lượt chạy còn thiếu 25 thư và 25 trạng thái đóng. Sau khi ghi báo cáo, agent kiểm lại cách tính và chỉ đọc form cập nhật ở các lượt cuối. Bảo hành dùng 45 yêu cầu, 1.087.086 token và 312,3 giây chờ hạn mức trong 580,1 giây. Toàn job dùng 82 yêu cầu và 1.997.938 token, với 0 lỗi 429 và một timeout V Flash ở B2B. Cả hai ca đủ điều kiện chạy lại trên 0.118.0. [Điểm 0.114.0](../../.harness-runs/local/web-v114-focused/score.json) · [Báo cáo bảo hành đã lưu](../../.harness-runs/local/web-v114-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__nNAfuMw/artifacts/app/output/answer.json)

Trong ca B2B 0.118.0, các lượt chọn hàng theo chỉ mục trả `reused_prefetch: true`. Một số lượt sau vẫn mở từng trang JSON lưu trên một dòng và bị cắt văn bản. 0.119.0 trả thêm thân thư và hàng đính kèm đã lập chỉ mục cho nhóm tối đa tám trang được chọn, đọc tệp JSONL trong container và không tải lại từ dịch vụ. Ca bảo hành 0.114.0 đã có báo cáo đúng lược đồ nhưng còn chưa ghi, nên 0.119.0 dùng lời nhắc thực thi ngắn khi có báo cáo và chưa có xác nhận ghi. Lời nhắc giữ các ràng buộc riêng của đề, yêu cầu kiểm phạm vi và đọc lại trạng thái theo từng lô. Kiểm thử chọn đúng thông tin của hàng đã yêu cầu và kiểm lời nhắc kiểm trạng thái trong lượt đầu có báo cáo. **208 kiểm thử harness** và fixture 29 thư đạt. Snapshot `40882da15fca397b436b2a3aae76251c6b558453bb1ba5381028ddc6b0ed1038` được gộp vào 0.120.0 trước khi chạy Harbor. [Trajectory B2B 0.118.0](../../.harness-runs/local/web-v118-focused/jobs/public/d5.don-hang-b2b.s0101__Nny8pxG/agent/trajectory.json)

Ca B2B 0.118.0 dừng sau **584,8 giây** với 40 yêu cầu, 904.918 token, 312,3 giây chờ hạn mức, một timeout V Swift và 0 lỗi 429. Lô đầu đã có dấu trên 22/22 PDF. Agent lập chỉ mục lại lần lượt với giới hạn hai và bốn trang, rồi tiếp tục mở lại văn bản và danh sách thư. Chưa có đơn, thư hoặc báo cáo đích. [Điểm tiến độ 0.118.0](../../.harness-runs/local/web-v118-focused/score-progress.json)

Bảo hành 0.118.0 tải 25 tệp từ trang danh sách và lần đầu không nối được serial với thư vì tên thật và tên tạm trong chỉ mục PDF khác nhau. Bản 0.120.0 dùng cơ chế giữ tên gốc đã có cho cả lô đính kèm lấy từ một trang. Tên được chuẩn hóa và tệp trùng có đường dẫn riêng, không ghi đè. Bản xem nhanh của chỉ mục thư trả mã thư, tên tệp và hàng có dấu chọn trong giới hạn 2.200 ký tự. Chỉ mục đầy đủ giữ cả dấu chéo. Fixture tắt mạng kiểm đúng **25 tên gốc và 25 đường dẫn duy nhất** trên trang danh sách. **208 kiểm thử harness và 43 kiểm thử chấm local** đạt. Snapshot `67d4c9e539c2080c301949805fc8b9e902ca5e4dd34456d26d2e0f592b9e2c5a` được xếp chạy các ca còn lỗi sau 0.118.0. [Trajectory bảo hành 0.118.0](../../.harness-runs/local/web-v118-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__raaVura/agent/trajectory.json) · [Fixture tên tệp](../../.harness-runs/local/fixture-web-listing-safe-names.sh) · [Lệnh chạy 0.120.0](../../.harness-runs/local/launch-web-v120-focused.sh) · [Lệnh xác minh 0.120.0](../../.harness-runs/local/launch-web-v120-verification.sh)

0.118.0 kết thúc **0/2**. Bảo hành dùng 585,1 giây, 42 yêu cầu, 1.046.878 token và 217 giây chờ hạn mức. Sau khi nối serial theo thứ tự tệp tải, báo cáo cuối có 26 khóa ở cấp gốc thay vì đối tượng `yeu_cau`, và còn thiếu các thay đổi trên ứng dụng. Tổng hai ca là 82 yêu cầu và 1.951.796 token, với 0 lỗi 429, một timeout V Swift ở B2B và một timeout V Pro ở bảo hành. 0.120.0 chạy lại cả hai ca với cùng tùy chọn. [Điểm 0.118.0](../../.harness-runs/local/web-v118-focused/score.json)

0.120.0 hoàn thành ca B2B trong **560,0 giây** với 33 yêu cầu, 950.942 token, 229,1 giây chờ hạn mức, 0 lỗi 429 và 0 timeout. Bộ chấm xác nhận `answer.json`, hai đơn, sáu dòng hàng và hai thư đúng. Ca còn thiếu một đơn, ba dòng hàng và thư tương ứng. Agent đã đọc thư còn thiếu nhưng lúc lập kế hoạch chỉ đưa vào hai khách có đơn kèm PDF. Ca bảo hành dừng do `KeyError: 'path'` sau 198,2 giây và 17 yêu cầu, trước khi có artifact hợp lệ. Lỗi phát sinh khi ghép ảnh nhiều trang từ chỉ mục PDF. [Điểm 0.120.0](../../.harness-runs/local/web-v120-focused/score.json)

Bản 0.121.0 đưa mã và tiêu đề thư mới nhất của từng người gửi vào chỉ mục. Kế hoạch cho tác vụ cần phản hồi thư trong ngày phải có thao tác phản hồi hoặc nêu mã thư mới nhất và lý do bỏ qua trong mục kiểm tra. Với ảnh PDF ghép, công cụ trả đường dẫn chỉ mục và vòng lặp dùng metadata khả dụng khi ảnh không có đường dẫn riêng. Fixture tắt mạng xác nhận hai lô ảnh có đường dẫn đúng, mỗi lô tám ảnh, và toàn bộ **25/25 PDF** tìm được trang có dấu. **209 kiểm thử harness** đạt, gồm kế hoạch bỏ sót người gửi và gửi ảnh ghép thiếu metadata. Snapshot `da308e79da66d7ae2a3abe929162b3ad5119e052b9899282292aebf0add2dcaf` chạy lại hai ca sau 0.120.0. [Fixture ảnh PDF ghép](../../.harness-runs/local/fixture-web-warranty-visual-fallback-v121.sh) · [Lệnh chạy 0.121.0](../../.harness-runs/local/launch-web-v121-focused.sh) · [Lệnh xác minh 0.121.0](../../.harness-runs/local/launch-web-v121-verification.sh)

Ca B2B 0.121.0 đã nhận thân thư cho nhóm bốn thư gồm cả thư đặt hàng không có tệp. Agent tiếp tục đọc lại chứng từ và chưa gọi `record_web_plan` trước khi dừng ở **586,2 giây**. Trial dùng 37 yêu cầu, 930.703 token và 242,3 giây chờ hạn mức, với một timeout V Swift, một timeout V Flash và 0 lỗi 429. 0.122.0 dành một lượt ghi kế hoạch khi còn tối đa 225 giây và vẫn còn thời gian thực thi. Kế hoạch có `pending` chưa được dùng để ghi, để agent có thể nêu rõ phần còn thiếu và tiếp tục kiểm. Fixture xác nhận lượt buộc lập kế hoạch, kiểm kế hoạch chưa đủ và các luồng cũ. **210 kiểm thử harness** đạt. Snapshot `7c3567aab242ba61e97bfa59e85f3b76d264173501526058613b738a0e298c42` được xếp chạy các ca còn lỗi sau 0.121.0. [Điểm tiến độ 0.121.0](../../.harness-runs/local/web-v121-focused/score-progress.json) · [Lệnh chạy 0.122.0](../../.harness-runs/local/launch-web-v122-focused.sh) · [Lệnh xác minh 0.122.0](../../.harness-runs/local/launch-web-v122-verification.sh)

Fixture host chạy lại kế hoạch B2B từng ghi hai đơn trên 0.120.0 bằng phạm vi thư đã tải trên 0.121.0. Công cụ phát hiện sáu người gửi chưa được xét, gồm thư đặt hàng bị bỏ sót, và dừng trước mọi thao tác ghi. [Fixture kiểm phạm vi kế hoạch](../../.harness-runs/local/fixture-web-mail-plan-coverage.py)

0.121.0 kết thúc **0/2**. Bảo hành đã lưu báo cáo **25/25 mục khớp gói 100**. Artifact ứng dụng thiếu 25 thư và 25 lần đóng phiếu. Hai script sau khi đã có báo cáo vẫn tính lại và lần lượt gặp lỗi thiếu import `datetime` và cộng số nguyên với `timedelta`. Ca bảo hành dùng 35 yêu cầu, 971.233 token và 242,7 giây chờ hạn mức trong 580,1 giây, với 0 lỗi 429 và 0 timeout. [Điểm 0.121.0](../../.harness-runs/local/web-v121-focused/score.json) · [Báo cáo bảo hành 0.121.0](../../.harness-runs/local/web-v121-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__qA63FiC/artifacts/app/output/answer.json)

Trong ca bảo hành 0.121.0, agent đọc được đúng nhãn ngày và trạng thái qua một script, rồi các script tiếp theo lại dùng nhãn hoặc cấu trúc khác và tạo kết quả trung gian sai. 0.123.0 bổ sung `load_web_records` cho `build_json`, trả trường theo chính nhãn đã đọc và giữ đầy đủ hàng của mỗi bảng. Harness lưu đường dẫn và lược đồ các lô đã đọc, dành một lượt tính báo cáo khi đã có ít nhất hai lô có nhãn và còn tối đa 250 giây. Fixture kiểm giữ nguyên nhãn, các hàng, và chuyển sang tính từ đúng đường dẫn lô trước pha ghi. **211 kiểm thử harness** đạt. Snapshot `f715e81cbeb6c9c7d20c9cfb1dc5284f5c53060f8a6ee441534f022cd9232563` được gộp vào 0.124.0 trước khi chạy Harbor.

0.124.0 dùng `update_web_state` cho luồng có báo cáo JSON hợp lệ, lô dữ liệu đã lưu và ứng dụng còn thiếu xác nhận ghi. Công cụ đọc báo cáo vào biến `report`, kiểm lược đồ rồi chạy script với các tiện ích web hiện có. Báo cáo không cần tính lại trong script cập nhật. Fixture tắt mạng xác nhận một lần gửi đổi trạng thái và GET đọc lại đúng. Chạy script lần hai thấy trạng thái đã lưu và không gửi lại. **212 kiểm thử harness** đạt. Snapshot `cac0c16c7071d45365e8d95018f37d15ab9c25cee740244f1c79c3dac41ba263` được gộp vào 0.125.0 trước khi chạy Harbor. [Fixture cập nhật từ báo cáo](../../.harness-runs/local/fixture-web-update-saved-report.sh)

Trong ca B2B 0.122.0, lượt gửi chưa có kế hoạch bị chặn nhưng làm mất lô thư đã đọc. Sau đó `record_web_plan` nhận ba mục tạo đơn, thiếu bước đối chiếu phản hồi theo người gửi. 0.125.0 giữ lô thư khi thao tác chưa được phép chạy, và dành lượt kế tiếp để hoàn thành kế hoạch trong ngân sách. Kiểm thử xuyên vòng lặp xác nhận lệnh bị chặn, phạm vi thư vẫn có trong bộ kiểm và kế hoạch bỏ sót người gửi bị từ chối. **213 kiểm thử harness** đạt. Snapshot `6992a215b32f3af219708cf5eb9368d9db19d537da0dd20e88bd6413e35d2091` được gộp vào 0.126.0 trước khi chạy Harbor. [Trajectory B2B 0.122.0](../../.harness-runs/local/web-v122-focused/jobs/public/d5.don-hang-b2b.s0101__hKbbFsB/agent/trajectory.json)

B2B 0.122.0 xác định được ba đơn nhưng chỉ ghi hai đơn và bốn dòng vì dùng một lượt model cho mỗi POST. Ca dừng ở **580,1 giây**, 27 yêu cầu, 816.891 token, 279,3 giây chờ hạn mức, 0 lỗi 429 và 0 timeout. Khi đã xác nhận kế hoạch và còn thiếu báo cáo, 0.126.0 nạp kế hoạch vào `build_json` và dành lượt kế tiếp cho script ghi theo lô, đọc lại trạng thái và lưu báo cáo. Fixture kiểm tool được ưu tiên sau khi lưu kế hoạch và script đọc đúng giá trị trong kế hoạch. **214 kiểm thử harness** đạt. Snapshot `f52c0f6631ed936390d132de586d2da0e77eada96c87f882d2c83be5d6992559` được gộp vào 0.127.0 trước khi chạy Harbor. [Điểm tiến độ 0.122.0](../../.harness-runs/local/web-v122-focused/score-progress.json)

Bảo hành 0.122.0 hai lần truyền danh sách URL dưới dạng chuỗi JSON và nhận lỗi tham số trước khi tải. 0.127.0 giải mã mảng JSON nếu model bọc thêm lớp chuỗi, rồi áp lại giới hạn số lượng và kiểm origin. Khi thiếu `cookie_file` và mọi URL cùng origin, tool tái sử dụng đường dẫn cookie đã quan sát nếu origin đó chỉ có đúng một đường dẫn. Kiểm thử xác nhận một lô 25 URL, kiểm đọc tách origin và không gửi cookie khi lẫn origin. **215 kiểm thử harness** đạt. Snapshot `1faadb831c0a296a9ee166dcc682f940528c010625785c5dae35c89055121b99` được gộp vào 0.128.0 trước khi chạy Harbor. [Trajectory bảo hành 0.122.0](../../.harness-runs/local/web-v122-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__ggcGHjW/agent/trajectory.json)

Cùng lượt bảo hành gọi `read_web_rows` với đường dẫn chỉ mục 26 phiếu đã tải trước đó. 0.128.0 hỗ trợ chọn vị trí từ lô đã quan sát qua cả `read_web` và `read_web_rows`. Tool không tự tải tệp đính kèm nếu lô nguồn không tải tệp, và lần ghi ứng dụng làm mất hiệu lực phần dùng lại trong bộ nhớ. Kiểm thử xác nhận chọn đúng trang đã lưu, không có GET mới và từ chối chỉ mục chưa quan sát. **216 kiểm thử harness** đạt. Snapshot `af35aa7bde273add758c922a9bdaf923720022dd760692944f5fa8330d04ef31` chạy các ca còn lỗi sau 0.122.0. [Lệnh chạy 0.128.0](../../.harness-runs/local/launch-web-v128-focused.sh) · [Lệnh xác minh 0.128.0](../../.harness-runs/local/launch-web-v128-verification.sh)

0.122.0 kết thúc **0/2**. Bảo hành ghi báo cáo 26 mục, trong đó 7/25 mục đúng hoàn toàn theo bản tham chiếu và một mục ngoài phạm vi. Cả 25 thư phản hồi và 25 thay đổi phiếu còn thiếu. Trial dùng **581,3 giây**, 42 yêu cầu, 1.034.949 token và 305,3 giây chờ hạn mức, với 0 lỗi 429 và một timeout V Flash. Cùng job hai ca dùng 69 yêu cầu, 1.851.840 token và 584,6 giây chờ hạn mức. Cả hai ca được chọn lại trên 0.128.0. [Điểm 0.122.0](../../.harness-runs/local/web-v122-focused/score.json)

Chấm lại tám artifact từng đạt từ năm job cũ với tham chiếu gói 100 và rubric hiện hành. Cả tám vẫn đạt. Với bảy ca baseline đã đạt và ca mã giảm giá 0.95.0, lịch sử xác nhận **16/18 task từng đạt điểm 1 trên nhiều phiên bản**. Ca B2B và ca bảo hành cùng số `s0101` chưa đạt. Báo cáo cùng phiên bản cho toàn nhóm vẫn là baseline 0.51.0 với 7/18. [Lệnh chấm lịch sử](../../.harness-runs/local/rescore-web-historical-100.sh) · [0.84.0](../../.harness-runs/local/web-v084-historical-100/score.json) · [0.76.0](../../.harness-runs/local/web-v076-historical-100/score.json) · [0.71.0](../../.harness-runs/local/web-v071-historical-100/score.json) · [0.70.0](../../.harness-runs/local/web-v070-historical-100/score.json) · [0.59.0](../../.harness-runs/local/web-v059-historical-100/score.json)

Trên 0.128.0, lượt dự phòng ở 221 giây còn lại tạo kế hoạch gồm ba đơn và ba thư. Kế hoạch bị chặn vì nhãn tiền nằm cùng dòng với lời chào. 0.129.0 chuyển nhãn nguyên văn duy nhất đứng sau một câu sang dòng riêng, giữ nguyên giá trị. Khi thiếu người gửi hoặc tham chiếu thư cũ, tool trả các mục cần đối chiếu cùng lượt và dành một lượt sửa kế hoạch. Replay đúng kế hoạch lỗi trên 0.128.0 xác nhận còn năm người gửi chưa được xét và một thư dùng mã cũ. Replay dừng trước mọi thao tác ghi. **216 kiểm thử harness** đạt. Snapshot `f33ea08f4c23ee4a6370c3d0ad4b1afaa6d4ea4f3b08b13b03830b82fa431e23` được xếp chạy các ca còn lỗi sau 0.128.0. [Fixture kế hoạch](../../.harness-runs/local/fixture-web-mail-plan-inline-label.py) · [Lệnh chạy 0.129.0](../../.harness-runs/local/launch-web-v129-focused.sh) · [Lệnh xác minh 0.129.0](../../.harness-runs/local/launch-web-v129-verification.sh)

B2B 0.128.0 dừng theo hạn mức ở **580,0 giây**, dùng 32 yêu cầu, 910.626 token và 225,6 giây chờ hạn mức, với 0 lỗi 429 và 0 timeout. Báo cáo có danh sách lệch giá rỗng và chưa có thay đổi ứng dụng. Kiểm thử tích hợp riêng của công cụ lập kế hoạch chạy ứng dụng tắt mạng, đọc kế hoạch đã lưu, ghi hai đơn thử và hai dòng chi tiết, rồi đọc lại được cả hai đơn trong cùng một script. Kết quả này xác minh luồng ghi phụ thuộc mã vừa sinh. [Điểm tiến độ 0.128.0](../../.harness-runs/local/web-v128-focused/score-progress.json) · [Fixture ghi lô đơn](../../.harness-runs/local/fixture-web-planned-order-batch.sh)

0.128.0 kết thúc 0/2, với một ca có điểm. Bảo hành tạo báo cáo 20 mục, sau đó gateway từ chối `update_web_state` vì nhánh gửi ảnh đã thay danh sách công cụ trước khi gọi. Trial kéo dài 531,8 giây, 38 yêu cầu, 929.937 token và 247,3 giây chờ hạn mức. [Điểm 0.128.0](../../.harness-runs/local/web-v128-focused/score.json)

0.129.0 kết thúc 0/2. B2B gặp phản hồi bị cắt liên tiếp và dừng sau 478,0 giây, 26 yêu cầu, 692.070 token và 136,4 giây chờ hạn mức. Kế hoạch có ba mục cần kiểm, kèm một mục loại bỏ có giá trị rỗng, nên bộ kiểm trả lỗi chung. Bảo hành dừng ở 580,0 giây sau 43 yêu cầu, 1.019.321 token và 351,5 giây chờ hạn mức, chưa lưu báo cáo đích. Cả hai không có lỗi 429 hoặc timeout. [Điểm 0.129.0](../../.harness-runs/local/web-v129-focused/score.json)

0.130.0 giữ công cụ cập nhật trong yêu cầu có ảnh. Script do `build_json` và `update_web_state` chạy được lưu vào tệp tạm, và traceback chỉ dòng để sửa tiếp thay vì viết lại toàn bộ. Nếu kế hoạch có `pending`, công cụ trả đúng phần thiếu và không cho chạy thao tác ghi. Luồng web cũng có một lượt phục hồi thực thi ngắn nếu phản hồi liên tiếp bị cắt trước pha dự phòng. **217 kiểm thử harness** đạt, gồm kiểm danh sách công cụ khi có ảnh và đường dẫn của script lỗi. Fixture cập nhật đọc lại đúng trạng thái và kiểm lượt lặp không ghi thêm. Snapshot `0cdeb7681f27a6c1bc510031fd7f7038fb229a2e1ee0fcb54ee9e63580d041f5` chạy lại hai ca sau 0.129.0. [Lệnh chạy 0.130.0](../../.harness-runs/local/launch-web-v130-focused.sh) · [Lệnh xác minh 0.130.0](../../.harness-runs/local/launch-web-v130-verification.sh)

Fixture phạm vi đầy đủ của công cụ cập nhật nạp báo cáo do lượt bảo hành 0.121.0 tạo và đọc người nhận qua hộp thư của ứng dụng thử. Một script gửi 25 thư, đóng 25 phiếu, kiểm trạng thái từng phiếu và giữ nguyên báo cáo. **50 POST trong 4,31 giây**. Lượt chạy lại dùng 25 phản hồi thư đã lưu, không đóng lại phiếu, trong 1,775 giây. Fixture xác minh thao tác ứng dụng sau khi đã có báo cáo, còn điểm Harbor phụ thuộc agent tự tạo báo cáo và thực thi từ nguồn. [Fixture bảo hành theo lô](../../.harness-runs/local/fixture-web-warranty-report-batch.sh)

Kế hoạch B2B 0.130.0 còn thiếu phép tính phần giao khi agent dùng lượt dự phòng ở 203 giây. Ca dừng sau **581,3 giây**, 34 yêu cầu, 934.006 token và 267,6 giây chờ hạn mức, với 0 lỗi 429 và 0 timeout. Chưa ghi báo cáo hoặc thay đổi ứng dụng. 0.131.0 bổ sung phép tính số dư theo khóa ghép. Lời gọi nhận số lượng gốc, các lần thay thế hoặc hoàn tác đã lọc và xếp đúng thứ tự, cùng các lượt giao đủ điều kiện từ nguồn. Kết quả giữ số dư riêng từng khóa trước khi cộng theo mã hàng. Fixture chạy sáu dòng phụ lục hợp lệ và hai dòng giao đã nhận, khớp cả bốn số lượng đã lưu và được chấm đúng ở lượt 0.120.0. **218 kiểm thử harness và 43 kiểm thử chấm local** đạt. Snapshot `1a3cc26a765d859330b7b098070d85a8179e2eb26e18b5a472e8b35e6f93c3ea` sẽ chỉ chạy ca lỗi trên 0.130.0. [Điểm tiến độ 0.130.0](../../.harness-runs/local/web-v130-focused/score-progress.json) · [Fixture phép tính số dư](../../.harness-runs/local/fixture-web-quantity-ledger.py) · [Lệnh chạy 0.131.0](../../.harness-runs/local/launch-web-v131-focused.sh) · [Lệnh xác minh 0.131.0](../../.harness-runs/local/launch-web-v131-verification.sh)

Trong bảo hành 0.130.0, lần dùng `load_web_records` nhận `data_path` của một trang đã đọc thay vì chỉ mục lô, khiến script dừng. 0.132.0 nhận cả hai kiểu đường dẫn với cùng kết quả theo URL và kiểm lược đồ của trang đơn. Fixture xác nhận kết quả nhất quán tại cùng URL, gồm nhãn trường và toàn bộ bảng. Thay đổi số dư của 0.131.0 được gộp vào 0.132.0 trước khi chạy Harbor. **218 kiểm thử harness** đạt. Snapshot `8d2b68acd258c763d4dc31daf0e454892b4380a9bd81640dbdbc3694acda4fb9` được xếp chạy các ca còn lỗi sau 0.130.0. [Trajectory bảo hành 0.130.0](../../.harness-runs/local/web-v130-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__9vW5DxV/agent/trajectory.json) · [Lệnh chạy 0.132.0](../../.harness-runs/local/launch-web-v132-focused.sh) · [Lệnh xác minh 0.132.0](../../.harness-runs/local/launch-web-v132-verification.sh)

0.130.0 kết thúc **0/2**. Bảo hành gọi được `update_web_state` qua gateway và dùng công cụ để kiểm tra báo cáo trước khi gửi. Báo cáo cuối có 26 mục, gồm 7/25 mục khớp hoàn toàn và một phiếu ngoài phạm vi, chưa có thay đổi ứng dụng. Bảo hành dùng 580,0 giây, 44 yêu cầu, 1.050.887 token và 288,2 giây chờ hạn mức. Toàn job dùng 78 yêu cầu, 1.984.893 token, 555,8 giây chờ hạn mức, 0 lỗi 429 và 0 timeout. 0.132.0 đã chọn lại cả hai ca. [Điểm 0.130.0](../../.harness-runs/local/web-v130-focused/score.json)

Trên 0.132.0, kế hoạch B2B gồm ba đơn và ba thư bị từ chối trước khi kiểm nghiệp vụ do một căn cứ dài 849 ký tự. 0.133.0 cho phép tối đa 1.200 ký tự cho mỗi căn cứ trong giới hạn 40 kB của toàn kế hoạch. Chạy lại payload lỗi xác nhận bộ kiểm tiếp tục phát hiện năm người gửi chưa xét và một mã thư trả lời cũ. Trong các lượt đã chọn để lập hoặc sửa kế hoạch, thực thi kế hoạch đã duyệt và cập nhật từ báo cáo, agent dùng chế độ trả lời thực thi để dành ngân sách hoàn thành lệnh. Lựa chọn model và giới hạn lượt giữ theo cấu hình hiện tại. Fixture kiểm tùy chọn gateway của lượt lập kế hoạch và dấu vết chế độ thực thi của lượt cập nhật. **218 kiểm thử harness** đạt. Snapshot `bc245dbb179766e25fcf976b7d27390f98433cf84075ee8814b5caa389387a64` được xếp chạy ca còn lỗi sau 0.132.0. [Fixture kiểm căn cứ](../../.harness-runs/local/fixture-web-plan-basis.py) · [Lệnh chạy 0.133.0](../../.harness-runs/local/launch-web-v133-focused.sh) · [Lệnh xác minh 0.133.0](../../.harness-runs/local/launch-web-v133-verification.sh)

B2B 0.132.0 kết thúc ở **580,1 giây** do hết ngân sách gateway. Trial dùng 33 yêu cầu, 899.887 token và 246,8 giây chờ hạn mức, với 0 lỗi 429 và 0 timeout. Chưa có báo cáo hoặc thay đổi ứng dụng sau lượt sửa kế hoạch. [Điểm tiến độ 0.132.0](../../.harness-runs/local/web-v132-focused/score-progress.json)

Trong bảo hành 0.132.0, lô chọn đủ 25 thư ban đầu chưa tải tem. Agent phải tải lại theo nhóm, trong đó lô năm PDF đã lập chỉ mục nhưng chưa được nối về thư. 0.134.0 nhận yêu cầu đọc tem đính kèm và mặc định tải tệp khi chọn hàng từ bảng hộp thư đã quan sát. Các bảng khác và lựa chọn tải tệp tường minh giữ hành vi theo tham số. Công cụ nối PDF về thư cả với lô dưới tám tệp. Kiểm thử xuyên vòng lặp xác nhận mặc định theo bảng, quyền chọn bỏ tải và nối lô ba PDF. **218 kiểm thử harness** đạt. Bản này kế thừa snapshot 0.133.0 trước khi chạy Harbor. Snapshot `87461bfa274b7ccdbc60601e7dd56bf522c719de3e24ecf6ed93c44bbde2dd14` chỉ chạy các ca còn lỗi sau 0.132.0. [Trajectory bảo hành 0.132.0](../../.harness-runs/local/web-v132-focused/jobs/public/d5.tra-cuu-bao-hanh.s0101__Yr77N8U/agent/trajectory.json) · [Lệnh chạy 0.134.0](../../.harness-runs/local/launch-web-v134-focused.sh) · [Lệnh xác minh 0.134.0](../../.harness-runs/local/launch-web-v134-verification.sh)

Trong bảo hành 0.132.0, gateway cắt phản hồi đầu của lượt `update_web_state` khi còn 222 giây. Harness đánh dấu đã dùng lượt ưu tiên nên lần sau quay về lệnh thăm dò. 0.135.0 chỉ đánh dấu đã dùng sau khi nhận phản hồi hoàn chỉnh, và chỉ cho công cụ đã chọn. Kiểm thử gây phản hồi `length` rồi xác nhận lượt kế tiếp vẫn yêu cầu cập nhật từ báo cáo. **218 kiểm thử harness** đạt. Bản này kế thừa 0.134.0 và snapshot `1526d8c2b793ccba7c06d66563723f1bb9e347ef9178f89a12f8afb684e865da` được xếp chạy các ca còn lỗi trên 0.132.0. [Lệnh chạy 0.135.0](../../.harness-runs/local/launch-web-v135-focused.sh) · [Lệnh xác minh 0.135.0](../../.harness-runs/local/launch-web-v135-verification.sh)

0.132.0 kết thúc **0/2**. Bảo hành dừng ở 580,1 giây, 43 yêu cầu, 1.056.189 token và 284,1 giây chờ hạn mức, với 0 lỗi 429 và 0 timeout. Artifact cuối có 26 mục, gồm 7/25 mục khớp và một phiếu ngoài phạm vi. 25 thư và 25 trạng thái đóng vẫn thiếu. Toàn job dùng 76 yêu cầu, 1.956.076 token và 530,8 giây chờ hạn mức. 0.135.0 đã chọn lại cả hai ca. [Điểm 0.132.0](../../.harness-runs/local/web-v132-focused/score.json)

0.135.0 kết thúc **0/2**. B2B ghi ba đơn và bốn thư, thiếu chín dòng hàng, báo cáo sai danh sách lệch giá. Bảo hành đã đóng 25 phiếu và gửi 25 thư qua `update_web_state`. Còn ba mục báo cáo sai và ba thư không khớp. Hai ca dùng 81 yêu cầu, 2.050.824 token, 608,3 giây chờ hạn mức, không có 429 hoặc timeout. 0.136.0 làm rõ phạm vi phản hồi thư hỏi giá và trình tự thêm dòng hàng trước khi gửi xác nhận. Công cụ cập nhật tiếp tục lấy báo cáo từ tệp đã lưu khi model truyền thêm tham số `report`, và giới hạn thời gian script ở 90 giây nếu model yêu cầu từ 91 đến 120 giây. **219 kiểm thử harness và 43 kiểm thử chấm local** đạt. Bản này được giữ để chấm đủ 18 task theo yêu cầu chốt nhóm. [Điểm 0.135.0](../../.harness-runs/local/web-v135-focused/score.json) · [Lệnh chấm đủ 18 task](../../.harness-runs/local/launch-web-v136-all18.sh)

### Tái lập baseline

Chạy trong WSL từ gốc repo với venv Track 2, Docker và `kit/.env.team` đã cấu hình. Lệnh `score` chấm artifact ở job hiện có và lưu báo cáo mới.

Tạo bản tham chiếu web 100 nếu thư mục đích chưa có. Lệnh chấm lại lấy đúng 18 mã từ báo cáo baseline và truyền từng mã bằng `--task`.

```bash
python .harness-runs/local/materialize-web-100-reference.py
bash .harness-runs/local/rescore-web-100.sh web-v051-baseline-web-100 \
  .harness-runs/local/web-v051-baseline/jobs/public
bash .harness-runs/local/rescore-web-100.sh web-reference-verified-100 \
  ground-truth/public-web-100/job
python .harness-runs/local/fixture-web-warranty-calculate.py ground-truth/public-web-100
```

```bash
mapfile -t ids < <(sed -n '/^| K1[89] \|^| K2[012] /p' PUBLIC_TASKS.md | grep -oE 'kit/tasks/public/[^/]+/instruction\.md' | cut -d/ -f4)
tasks=()
for id in "${ids[@]}"; do tasks+=(--task "$id"); done
python local_eval/track2 local run -n 2 --name web-v051-baseline-repro "${tasks[@]}" \
  --agent-source .harness-runs/local/web-v051-baseline/agent-src/personal_harness
python local_eval/track2 local score --name web-v051-baseline-rescore-repro "${tasks[@]}" \
  --job .harness-runs/local/web-v051-baseline/jobs/public
python -m unittest discover -s local_eval
PYTHONPATH=src python -m unittest discover -s tests
```

```bash
python local_eval/track2 local run -n 2 --name web-v053-diagnosis-repro \
  --agent-source .harness-runs/local/web-v053-candidate/personal_harness \
  --ak max_turns=32 --ak specialist_model=vnptai-hackathon-2026/v-pro \
  --task d5.don-hang-b2b.s0100 --task d5.don-hang-b2b.s0101 \
  --task d6.ap-dung-ma-giam-gia.s0105 --task d5.tra-cuu-bao-hanh.s0101 \
  --task d5.ho-so-du-thau.s0101 --task d5.ho-so-du-thau.s0104
python local_eval/track2 local run -n 1 --name web-v056-write-retry-repro \
  --agent-source .harness-runs/local/web-v056-candidate/personal_harness \
  --ak max_turns=32 --ak specialist_model=vnptai-hackathon-2026/v-pro \
  --task d5.don-hang-b2b.s0100 --task d5.don-hang-b2b.s0101 \
  --task d5.ho-so-du-thau.s0104 --task d6.ap-dung-ma-giam-gia.s0105
diagnostic_tasks=()
while IFS= read -r id; do diagnostic_tasks+=(--task "$id"); done < <(
  python -c 'import json, sys; report=json.load(open(sys.argv[1], encoding="utf-8")); [print(row["task"]) for row in report["tasks"] if row["score"] != 1]' \
    .harness-runs/local/web-v051-baseline-rescore/score.json
)
python local_eval/track2 local run -n 2 --name web-v059-diagnosis-repro \
  --agent-source .harness-runs/local/web-v059-candidate/personal_harness \
  --ak max_turns=32 --ak specialist_model=vnptai-hackathon-2026/v-pro \
  "${diagnostic_tasks[@]}"
retry_tasks=()
while IFS= read -r id; do retry_tasks+=(--task "$id"); done < <(
  python -c 'import json, sys; report=json.load(open(sys.argv[1], encoding="utf-8")); [print(row["task"]) for row in report["tasks"] if row["score"] != 1]' \
    .harness-runs/local/web-v059-diagnosis/score.json
)
python local_eval/track2 local run -n 1 --name web-v066-diagnosis-repro \
  --agent-source .harness-runs/local/web-v066-candidate/personal_harness \
  --ak max_turns=32 --ak specialist_model=vnptai-hackathon-2026/v-pro \
  "${retry_tasks[@]}"
```

Nếu ca dự thầu đại diện còn lỗi sau 0.66.0, tái lập đối chứng model bằng ba job tuần tự. Lệnh chọn ca chẩn đoán 0.70.0 nằm trong script theo dõi tại máy này. [Script chọn và chạy ca 0.70.0](../../.harness-runs/local/launch-web-v070-diagnosis.sh)

```bash
for model in v-flash v-swift v-pro; do
  python local_eval/track2 local run -n 1 --name "web-v066-tender-$model-repro" \
    --agent-source .harness-runs/local/web-v066-candidate/personal_harness \
    --ak max_turns=32 --model "$model" --task d5.ho-so-du-thau.s0104
done
```

```bash
python local_eval/track2 local run -n 1 --name web-v071-scoped-repro \
  --agent-source .harness-runs/local/web-v071-candidate/personal_harness \
  --ak max_turns=32 --ak specialist_model=vnptai-hackathon-2026/v-pro \
  --task d5.don-hang-b2b.s0100 --task d5.don-hang-b2b.s0101 --task d5.ho-so-du-thau.s0104 \
  --task d6.ap-dung-ma-giam-gia.s0105 --task d6.hoan-tien.s0101
python "$PWD/local_eval/track2" local run -n 1 --name web-v074-recovery-repro \
  --agent-source .harness-runs/local/web-v074-candidate/personal_harness \
  --ak max_turns=32 --ak specialist_model=vnptai-hackathon-2026/v-pro \
  --task d6.ap-dung-ma-giam-gia.s0105 --task d5.don-hang-b2b.s0101 \
  --task d5.ho-so-du-thau.s0101 --task d5.tra-cuu-bao-hanh.s0101
```

## 2026-12-26 · Thao tác qua X11 K14–K17

Tám biến thể dùng rubric trên host. Với form, bộ chấm đối chiếu từng trường đã lưu và toàn bộ diff của dịch vụ `gui`. Với đơn nghỉ phép, bộ chấm kiểm thêm mã lý do, hai tổng trong `answer.json` và các thay đổi ngoài phạm vi. Rubric chấp nhận các định dạng tương đương theo đề và cần manifest xác nhận thu đủ artifact. Cả tám tham chiếu đạt 1 khi tự kiểm. [Điểm tự kiểm ground truth](../../.harness-runs/local/x11-reference-check/score.json)

Baseline 0.47.0 đạt **5/8 (62,5%)**. Job chính chạy `-n 2` trong 785,2 giây. Một trial hợp đồng lỗi Docker Compose `getwd: no such file or directory` trước pha agent. Trial đó đạt 1 khi chạy lại `-n 1` trong job 58,2 giây với cùng snapshot `b78ebd95a179fbd9046712a56cf89f0712d3b06c1eb3dbf06000e770e8da2958`. Báo cáo gộp giữ cả hai lần thử. [Job baseline](../../.harness-runs/local/x11-v047-baseline/score.json) · [Chạy lại](../../.harness-runs/local/x11-v047-baseline-retry/score.json) · [Baseline gộp](../../.harness-runs/local/x11-v047-baseline-combined/score.json)

- Đơn nghỉ phép `s0106` lưu chính xác hai trong ba quyết định. Nhiều thao tác nhắm vào nhãn thay vì ô chọn lý do hoặc đổi hàng khi dùng phím mũi tên. Trial dùng hết 24 yêu cầu và chưa ghi JSON. [Trajectory](../../.harness-runs/local/x11-v047-baseline/jobs/public/d2.duyet-don-nghi-phep.s0106__ahWsSgp/agent/trajectory.json)
- Hóa đơn `s0103` đọc đúng thông tin và nhận ra địa chỉ bị làm mờ, nhưng lệnh nhập đã bỏ dấu tên cửa hàng và cụm `không đọc được`. [Trajectory](../../.harness-runs/local/x11-v047-baseline/jobs/public/d4.xem-tim-hoa-don.s0103__6rtDJ2K/agent/trajectory.json)
- Báo cáo `s0101` tính được tỷ suất từ trang đầu. Gateway trả `finish_reason=stop` với nội dung rỗng và không có lời gọi công cụ ở yêu cầu thứ hai. Pha agent kết thúc khi form chưa có dữ liệu. [Trajectory](../../.harness-runs/local/x11-v047-baseline/jobs/public/d4.xem-bao-cao.s0101__ZbvbCsv/agent/trajectory.json)

0.48.0 đọc trước PDF được chỉ định, bổ sung bảng ghi chú cho X11, và gộp thao tác chuột, nhập Unicode theo Tab, phím điều hướng và ảnh kiểm tra trong `view_screen`. OCR vùng cắt trả tọa độ pixel gốc. Khi phản hồi X11 rỗng, một yêu cầu phục hồi buộc gọi công cụ trong ngân sách hiện có. Bộ kiểm thử đạt 122 ca harness và 38 ca bộ chấm. Kiểm thử Xvfb/Tk trong image Track 2 xác nhận thay giá trị cũ bằng Unicode, xóa ô, chọn menu và chụp vùng sau thao tác. Hai artifact K09 chấm lại vẫn đạt 1 qua bộ chấm dùng chung. [Hồi quy bộ chấm K09](../../.harness-runs/local/x11-host-inventory-regression/score.json)

Lượt chẩn đoán 0.48.0 đạt **2/3**. Hóa đơn và báo cáo cùng đạt 1 với bảy yêu cầu mỗi task, trong 46,8 và 44,1 giây. Trial nghỉ phép tiếp tục bấm lại cùng một điểm sau khi ảnh cho thấy tab chưa đổi, hết 24 yêu cầu trong 237,6 giây. Job chạy `-n 2` trong 329,3 giây và dùng 38 yêu cầu, 573.946 token, 100,2 giây chờ hạn mức cộng qua các trial, 0 timeout và 0 lỗi 429. [Điểm chẩn đoán 0.48.0](../../.harness-runs/local/x11-v048-diagnosis/score.json) · [Trajectory nghỉ phép](../../.harness-runs/local/x11-v048-diagnosis/jobs/public/d2.duyet-don-nghi-phep.s0106__9dh7Nux/agent/trajectory.json)

0.49.0 thêm bấm theo phần chữ của nhãn, xác định tọa độ riêng khi OCR gộp hai nút hoặc tab trên cùng dòng. Công cụ trả ứng viên khi nhãn mơ hồ. Harness dùng chữ ký pixel để nhận biết chuỗi bấm không đổi màn hình và chặn lặp đúng chuỗi đó. Kiểm thử bổ sung xác nhận bấm đúng phần chữ, bỏ qua phím theo sau khi không tìm được nhãn và trả cảnh báo khi ảnh không đổi. Bộ kiểm thử harness đạt 124 ca.

Lượt 0.49.0 đạt **0/2**. `apt-get update` hết thời gian chờ 28 giây trong cả hai container và Tesseract không có sẵn. Agent nhầm vị trí tab khi ảnh có viền nhưng thiếu nhãn OCR, rồi dùng hết 24 yêu cầu mỗi task. Job `-n 2` mất 396,3 giây, dùng 48 yêu cầu và 671.943 token, chờ hạn mức 136,6 giây cộng qua hai trial, 0 timeout API và 0 lỗi 429. [Điểm 0.49.0](../../.harness-runs/local/x11-v049-leave/score.json) · [Trajectory s0100](../../.harness-runs/local/x11-v049-leave/jobs/public/d2.duyet-don-nghi-phep.s0100__NpvrFFX/agent/trajectory.json) · [Trajectory s0106](../../.harness-runs/local/x11-v049-leave/jobs/public/d2.duyet-don-nghi-phep.s0106__2GiStUS/agent/trajectory.json)

0.50.0 trả ảnh toàn màn hình theo kích thước và gốc pixel X11. Khi lời gọi bấm theo nhãn cần OCR chưa có, công cụ thử cài lại một lần trong container với thời hạn riêng. X11 dùng bảng ghi chú chung để giữ kế hoạch và bằng chứng đọc lại. Kiểm thử xác nhận giới hạn lần cài lại và ảnh gốc ở lượt đầu. Bộ kiểm thử harness đạt 125 ca.

Lượt 0.50.0 đầu bị ngắt giữa job và chưa thu đủ artifact. Trajectory ghi nhận OCR đã tìm đúng tab và mục menu. Hai biến thể được đưa vào job mới với cùng snapshot và `-n 1`. [Trajectory lượt bị ngắt](../../.harness-runs/local/x11-v050-leave/jobs/public/d2.duyet-don-nghi-phep.s0100__uALgtYi/agent/trajectory.json)

Trong lượt chạy lại 0.50.0, `s0100` xác định đúng kế hoạch nhưng chỉ lưu một quyết định duyệt. Agent đã ghi chú rằng hai đơn được xử lý dù artifact chỉ có một thay đổi. Các lệnh chọn mã bằng phím mũi tên tiếp tục xuất phát từ lựa chọn cũ và các cú bấm từ chối không đổi trạng thái. Trial dùng hết 24 yêu cầu trong 191,7 giây và thiếu báo cáo. [Trajectory s0100](../../.harness-runs/local/x11-v050-leave-retry/jobs/public/d2.duyet-don-nghi-phep.s0100__r5JeKSr/agent/trajectory.json)

`s0106` đạt 1 trong 223,2 giây với 20 yêu cầu. Agent chọn mã theo tọa độ mục nhìn thấy, đọc lại cả ba quyết định và tạo JSON. Job tuần tự 0.50.0 đạt **1/2** trong 511,1 giây với 44 yêu cầu, 749.507 token, 0 timeout và 0 lỗi 429. [Điểm 0.50.0](../../.harness-runs/local/x11-v050-leave-retry/score.json) · [Trajectory s0106](../../.harness-runs/local/x11-v050-leave-retry/jobs/public/d2.duyet-don-nghi-phep.s0106__bVXE2Mk/agent/trajectory.json)

0.51.0 cho phép chọn hàng, mở menu và chọn mục theo nhãn quan sát trong cùng lần gọi `view_screen`. Công cụ loại giá trị ở dòng ô đang đóng khỏi vùng tìm mặc định và giữ menu mở nếu mục không rõ. Agent nhận lại ảnh để xác minh hàng và mã trước quyết định. Khi hết lượt phục hồi gateway sau khi đã thấy X11, Harbor vẫn thu được trạng thái ứng dụng. Kiểm thử kiểm thứ tự thao tác, tọa độ mục, trường hợp không có mục trong danh sách và timeout cuối lượt. Xvfb/Tk xác nhận nhãn được nhận dạng bằng Tesseract và mục được lưu. Bộ kiểm thử đạt 127 ca harness và 38 ca bộ chấm.

Hai biến thể nghỉ phép đạt **2/2** trên 0.51.0. `s0100` đạt sau 145,5 giây và 13 yêu cầu, `s0106` sau 177,3 giây và 17 yêu cầu. Cả hai dùng thao tác chọn mục mới, đọc lại quyết định từ giao diện và lưu JSON. Job `-n 1` mất 472,3 giây với 574.796 token, 76,2 giây chờ hạn mức, 0 timeout và 0 lỗi 429. [Điểm hai biến thể](../../.harness-runs/local/x11-v051-leave/score.json) · [Trajectory s0100](../../.harness-runs/local/x11-v051-leave/jobs/public/d2.duyet-don-nghi-phep.s0100__2n3P9YZ/agent/trajectory.json) · [Trajectory s0106](../../.harness-runs/local/x11-v051-leave/jobs/public/d2.duyet-don-nghi-phep.s0106__Zute8cY/agent/trajectory.json)

Lượt `-n 2` cho sáu form trên cùng snapshot đạt **5/6**. Ở hóa đơn `s0100`, agent đã đưa địa chỉ đầy đủ vào `fill`. Ô nhập chỉ hiển thị đoạn cuối vì chuỗi dài hơn bề rộng ô. Sau khi agent thử sửa bằng phím tắt, artifact giữ hai bản nối tiếp của cùng địa chỉ và ba trường còn lại đúng. Kiểm thử Xvfb/Tk xác nhận `fill` thay toàn bộ chuỗi Unicode dài trong ô hẹp và ghi lại lần hai vẫn chỉ giữ một bản. Lặp đúng task lỗi với cùng snapshot để kiểm tra độ ổn định qua một trial riêng. [Điểm sáu form](../../.harness-runs/local/x11-v051-remaining/score.json) · [Trajectory hóa đơn s0100](../../.harness-runs/local/x11-v051-remaining/jobs/public/d4.xem-tim-hoa-don.s0100__Du6dGAd/agent/trajectory.json)

### Xác nhận 8/8 trên 0.51.0

Baseline đạt **5/8 (62,5%)**, bản cuối đạt **8/8 (100%)**. Ba job cuối khớp mã nguồn trong `src/personal_harness` theo SHA-256 `e87c5b2779c52799d1121921d51899404e3acd9de4efd9e4e90aebdb22bdb996`. Baseline và bản cuối dùng cùng ground truth và rubric X11. Báo cáo gộp chọn lần hoàn tất mới nhất của hóa đơn `s0100` và giữ lần 0 điểm trước đó trong `attempts`. Lượt chạy lại đọc đủ ba ảnh, nhập vào form và kiểm thông báo đã lưu. [Baseline gộp](../../.harness-runs/local/x11-v047-baseline-combined/score.json) · [Điểm cuối](../../.harness-runs/local/x11-v051-final/score.json) · [Trajectory hóa đơn chạy lại](../../.harness-runs/local/x11-v051-receipt-retry/jobs/public/d4.xem-tim-hoa-don.s0100__ykC7tm8/agent/trajectory.json)

| Task | Baseline 0.47.0 | Final 0.51.0 | Pha agent baseline (giây) | Pha agent final (giây) | Yêu cầu final |
| --- | ---: | ---: | ---: | ---: | ---: |
| `d2.duyet-don-nghi-phep.s0100` | 1 | 1 | 379,7 | 145,5 | 13 |
| `d2.duyet-don-nghi-phep.s0106` | 0 | 1 | 212,0 | 177,3 | 17 |
| `d4.xem-tim-hoa-don.s0100` | 1 | 1 | 22,8 | 48,7 | 7 |
| `d4.xem-tim-hoa-don.s0103` | 0 | 1 | 140,5 | 103,2 | 13 |
| `d4.xem-bao-cao.s0100` | 1 | 1 | 144,5 | 109,1 | 10 |
| `d4.xem-bao-cao.s0101` | 0 | 1 | 18,1 | 223,3 | 14 |
| `d4.xem-hop-dong.s0100` | 1 | 1 | 38,0 | 52,1 | 6 |
| `d4.xem-hop-dong.s0101` | 1 | 1 | 259,3 | 220,0 | 17 |

| Lượt | Song song | Thời gian job (giây) | Yêu cầu | Token | Timeout API | 429 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline chính 0.47.0 | 2 | 785,2 | 108 | 1.562.825 | 0 | 0 |
| Baseline chạy lại hợp đồng | 1 | 58,2 | 9 | 97.332 | 0 | 0 |
| Final nghỉ phép | 1 | 472,3 | 30 | 574.796 | 0 | 0 |
| Final sáu form | 2 | 843,6 | 84 | 1.424.112 | 0 | 0 |
| Final chạy lại hóa đơn | 1 | 128,8 | 7 | 79.602 | 0 | 0 |

Tám trial được chọn ở bản cuối dùng 97 yêu cầu và 1.612.143 token. Trung vị pha agent là 127,3 giây, pha dài nhất là 223,3 giây và tổng chờ hạn mức là 352,5 giây. Baseline dùng 117 yêu cầu và 1.660.157 token, trung vị 142,5 giây, pha dài nhất 379,7 giây và tổng chờ hạn mức 550,6 giây. Tính cả lần hóa đơn 0 điểm, bản cuối dùng 121 yêu cầu, 2.078.510 token và 544,9 giây chờ hạn mức. Đỉnh cửa sổ 60 giây theo mốc cấp hạn mức là 14 yêu cầu và 161.323 token ở baseline, 13 yêu cầu và 161.731 token ở bản cuối.

| Model | Yêu cầu baseline | Token baseline | Yêu cầu final được chọn | Token final được chọn |
| --- | ---: | ---: | ---: | ---: |
| V Flash | 36 | 602.020 | 32 | 590.984 |
| V Swift | 45 | 598.406 | 31 | 558.078 |
| V Pro | 36 | 459.731 | 34 | 463.081 |

Các dấu hiệu dẫn đến bản sửa là phản hồi rỗng, tọa độ nhãn gộp, lựa chọn menu còn giữ từ bản ghi trước và nhập Unicode. Chẩn đoán kiểm từng luồng trên cấu hình hỗn hợp hiện có. Không hình thành giả thuyết về lợi ích đổi model, nên giữ routing và không dùng kết quả đối chứng model cũ. Chưa đo xác suất đạt lại qua nhiều lượt độc lập, nhất là lúc ứng dụng chỉ hiển thị một phần của trường dài hoặc kho apt không phản hồi.

Hồi quy Harbor dùng một ca ngoài Goal, `d4.doi-chieu-nhap-kho.s0100` (K09), từng đạt 1 trên 0.24.0. Ca này cần đọc màn hình gốc, lật trang theo nhãn, nhập tên và số vào form rồi lưu. Trajectory 0.51.0 xác nhận đã đi qua các bước đó bằng `view_screen`. Điểm giữ ở 1 với `max_turns=32` như lượt tham chiếu. Job `-n 1` mất 114,6 giây, pha agent 40,5 giây, 5 yêu cầu, 52.747 token, 0 timeout và 0 lỗi 429. [Điểm hồi quy K09](../../.harness-runs/local/x11-v051-k09-regression/score.json) · [Trajectory K09](../../.harness-runs/local/x11-v051-k09-regression/jobs/public/d4.doi-chieu-nhap-kho.s0100__QKDwmXh/agent/trajectory.json)

Mã agent đổi ở `src/personal_harness/minimal_harness.py`, `file_tools.py` và `container_reader.py`. Bộ chấm và CLI đổi ở `local_eval/x11.py`, `scoring.py`, `track2`. Kiểm thử ở `tests/test_agent_runtime.py`, `tests/test_approval_workflows.py`, `local_eval/test_x11.py` và `local_eval/test_cli.py`. Hướng dẫn chạy được cập nhật trong `README.md` và `local_eval/README.md`. Bảng tiến độ K14–K17 được cập nhật trong `PUBLIC_TASKS.md`.

### Tái lập

Chạy trong WSL từ gốc repo, với Python 3.12, `harbor==0.27.0`, `openai==3.74.1` và starter kit có sẵn. `track2 local run` dùng `kit/.env.team` theo mặc định. Các lượt dùng 24 yêu cầu tối đa mỗi task, V Swift mặc định của gateway, V Pro ưu tiên với X11 và cả ba model VNPT sẵn sàng theo hạn mức.

```bash
tasks=(
  --task d2.duyet-don-nghi-phep.s0100 --task d2.duyet-don-nghi-phep.s0106
  --task d4.xem-tim-hoa-don.s0100 --task d4.xem-tim-hoa-don.s0103
  --task d4.xem-bao-cao.s0100 --task d4.xem-bao-cao.s0101
  --task d4.xem-hop-dong.s0100 --task d4.xem-hop-dong.s0101
)
python local_eval/track2 local run -n 2 --name x11-baseline-repro "${tasks[@]}" \
  --agent-source .harness-runs/local/x11-v047-baseline/agent-src/personal_harness
python local_eval/track2 local run -n 1 --name x11-baseline-contract-repro --task d4.xem-hop-dong.s0100 \
  --agent-source .harness-runs/local/x11-v047-baseline/agent-src/personal_harness
python local_eval/track2 local score --latest-completed --name x11-baseline-rescore "${tasks[@]}" \
  --job .harness-runs/local/x11-v047-baseline/jobs/public \
  --job .harness-runs/local/x11-v047-baseline-retry/jobs/public
snapshot=.harness-runs/local/x11-v051-leave/agent-src/personal_harness
python local_eval/track2 local run -n 1 --agent-source "$snapshot" --name x11-final-leave-repro "${tasks[@]:0:4}"
python local_eval/track2 local run -n 2 --agent-source "$snapshot" --name x11-final-forms-repro "${tasks[@]:4}"
python local_eval/track2 local run -n 1 --agent-source "$snapshot" --name x11-final-receipt-repro \
  --task d4.xem-tim-hoa-don.s0100
python local_eval/track2 local score --latest-completed --name x11-final-rescore "${tasks[@]}" \
  --job .harness-runs/local/x11-v051-leave/jobs/public \
  --job .harness-runs/local/x11-v051-remaining/jobs/public \
  --job .harness-runs/local/x11-v051-receipt-retry/jobs/public
python local_eval/track2 local run -n 1 --agent-source "$snapshot" --ak max_turns=32 \
  --name x11-k09-regression-repro --task d4.doi-chieu-nhap-kho.s0100
```

## 2026-12-26 · Đọc ảnh và PDF từ tệp K28–K32

Phạm vi gồm 8 task. Bộ chấm trên host kiểm định dạng CSV, XLSX và TXT, so nội dung với ground truth và kiểm SHA-256 PDF ở ba task yêu cầu giữ nguyên nguồn. Cả ba PDF tham chiếu có checksum khớp đầu vào trong kit. Rubric giữ số 0 đầu của mã phiếu, áp hai ngoại lệ `nguoi_nop` từ `PUBLIC_TASKS.md` và giữ nguyên hoa thường của tên cửa hàng trong XLSX. Kiểm thử gồm đầu ra đúng, sai, tương đương và bị thiếu. LibreOffice chạy trong container không có mạng đã chấp nhận công thức đúng và phát hiện công thức sai. Bộ chấm đạt 32 kiểm thử. [Kiểm tra ground truth 8/8](../../.harness-runs/local/documents-reference-verified/score.json)

Baseline 0.40.0 đạt **6/8 (75%)**. Job chạy với `-n 2`, tối đa 24 yêu cầu mỗi task, V Swift mặc định và V Pro bổ trợ, cho phép cả ba model theo hạn mức gateway. Mã agent có SHA-256 `0f137e9742f8ce26e97d20ed5a1acadfe1e82edbd462d78749b597e33fc2db2d`. Job mất 13 phút 14 giây. Trung vị pha agent là 180,5 giây và pha dài nhất là 305,6 giây. Có 124 yêu cầu, 1.145.566 token, 7 timeout, 0 lỗi 429 và 62,7 giây chờ cấp hạn mức cộng qua các trial. [Điểm baseline](../../.harness-runs/local/documents-v040-baseline/score.json)

- Phiếu viết tay `s0102` đọc nhầm một chữ số cuối trong số phiếu. Danh sách và số tiền của hai phiếu còn lại khớp. Agent mở từng ảnh và vùng cắt qua nhiều lượt, gặp ba timeout và dùng hết 24 yêu cầu. [Trajectory](../../.harness-runs/local/documents-v040-baseline/jobs/public/d4.hoa-don-viet-tay.s0102__VBQqCjh/agent/trajectory.json)
- Phiếu viết tay `s0104` lưu sai tên người nộp ở một phiếu. Ở một phiếu khác, agent áp dụng đúng quy tắc ưu tiên số tiền bằng chữ, nhưng đọc nhầm một từ chỉ hàng trăm nghìn. Các lần phóng to sau khi ghi CSV chủ yếu tập trung vào phiếu sai số tiền, chưa đối soát lại tên sai. [Trajectory](../../.harness-runs/local/documents-v040-baseline/jobs/public/d4.hoa-don-viet-tay.s0104__QnmkFot/agent/trajectory.json)
- Hai PDF công văn đều là scan năm trang. Agent tìm được tên ký ở trang cuối sau khi thử OCR ở cả năm trang hoặc xem thêm các trang giữa. PDF danh sách hàng có lớp chữ và được xử lý trong sáu yêu cầu. [Trajectory công văn s0100](../../.harness-runs/local/documents-v040-baseline/jobs/public/d4.trich-cong-van.s0100__ZqrYivX/agent/trajectory.json) · [Trajectory công văn s0101](../../.harness-runs/local/documents-v040-baseline/jobs/public/d4.trich-cong-van.s0101__8S6M7ds/agent/trajectory.json)

0.41.0 mở trước nguồn tài liệu nêu trong đề khi đầu ra là tệp bảng hoặc văn bản cục bộ. Agent nhận danh sách nguồn và tối đa bốn ảnh đầu. Với một PDF được chỉ định rõ có lượt trích đầu rỗng, agent nhận ảnh trang đầu và trang cuối kèm số trang. Prompt yêu cầu đọc riêng mã, tên, số tiền bằng số và số tiền bằng chữ ở biểu mẫu viết tay. Công cụ `write_outputs` có sẵn từ lượt đầu để ghi và mở lại tệp. Kiểm thử mock gateway xác nhận nhóm ảnh được giới hạn và trang PDF có nhãn trong yêu cầu model. Trajectory ghi đường dẫn, số trang và thông tin vùng quan sát. Bộ kiểm thử harness đạt 115 ca. Chấm lại artifact bảng lương K27 đi qua hàm so tệp nguồn dùng chung vẫn đạt 1. [Hồi quy bộ chấm](../../.harness-runs/local/documents-host-payroll-regression/score.json)

Ở 0.41.0, công văn `s0101` đạt 1 trong 17,2 giây với ba yêu cầu. Baseline cần 228,9 giây và 14 yêu cầu. Phiếu `s0104` sửa đúng số tiền bằng chữ trong 7 yêu cầu, nhưng vẫn sai tên người nộp. Agent kiểm lại tên của phiếu khác và số tiền của phiếu có tên sai. [Trajectory công văn](../../.harness-runs/local/documents-v041-diagnosis/jobs/public/d4.trich-cong-van.s0101__ptk5TBK/agent/trajectory.json) · [Trajectory phiếu s0104](../../.harness-runs/local/documents-v041-diagnosis/jobs/public/d4.hoa-don-viet-tay.s0104__EMwSMNZ/agent/trajectory.json)

0.42.0 lưu bản chép ngay sau khi mở nhóm ảnh đầu, giữ đường dẫn đi kèm mã, tên và số tiền. Ảnh toàn cảnh biểu mẫu viết tay có thước pixel để chọn vùng. Harness xử lý tối đa bốn lần mở ảnh hoặc vùng cắt thành công trong một lượt đọc tệp. Prompt đối soát yêu cầu đọc riêng các mã và tên đã ghi. Kiểm thử với image Track 2 kiểm kích thước ảnh có thước, vùng cắt theo tọa độ gốc và đường kết xuất thước X11 dùng chung. Bộ kiểm thử harness đạt 118 ca.

| Lượt chẩn đoán | Đạt 1 | Song song | Thời gian job (giây) | Yêu cầu | Token | Timeout | 429 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.41.0 | 1/3 | 2 | 421,6 | 34 | 473.671 | 2 | 0 |
| 0.42.0 | 1/2 | 2 | 255,2 | 16 | 117.521 | 3 | 0 |

0.41.0 còn ghi các dòng không có trong ảnh ở phiếu `s0102` sau khi chuyển qua nhiều vùng cắt mà chưa lưu bản chép. 0.42.0 đạt 1 ở phiếu `s0104` trong 63,8 giây với năm yêu cầu, sửa đúng cả tên và số tiền. Phiếu `s0102` đọc đúng cả ba mã và các giá trị tiền, còn sai tên người nộp ở một dòng. Trial này có ba timeout. [Chẩn đoán 0.41.0](../../.harness-runs/local/documents-v041-diagnosis/score.json) · [Chẩn đoán 0.42.0](../../.harness-runs/local/documents-v042-diagnosis/score.json) · [Trajectory phiếu s0102](../../.harness-runs/local/documents-v042-diagnosis/jobs/public/d4.hoa-don-viet-tay.s0102__29SGm3t/agent/trajectory.json)

Một lần chạy riêng `s0102` với snapshot 0.42.0 và `-n 1` vẫn sai cùng tên. Pha agent mất 160,4 giây với 6 yêu cầu, 47.842 token, một timeout và 0 lỗi 429. 0.43.0 thử đọc lại vùng chữ sau khi lưu, với một yêu cầu riêng chỉ nhận ảnh phóng to. Agent chọn nhầm vùng lý do ở `s0102` và bản chép kiểm chứa dữ liệu không có trong ảnh. Hai trial 0.43.0 còn sai tên người nộp, với 16 yêu cầu, 126.802 token, một timeout và 0 lỗi 429 trong job 153,9 giây với `-n 2`. [Chạy lại 0.42.0](../../.harness-runs/local/documents-v042-handwriting-retry/score.json) · [Chẩn đoán 0.43.0](../../.harness-runs/local/documents-v043-diagnosis/score.json)

0.44.0 bổ sung phần trên và dưới có chồng lấn cho `view_image`, giúp mở vùng có tên mà không cần đoán tọa độ chính xác. Lượt đọc lại riêng chỉ nhận vùng phóng to và yêu cầu chép đúng một trường nhìn thấy trên mỗi ảnh. Hai lượt đối soát có giới hạn 3.072 token đầu ra mỗi lượt. Bộ kiểm thử đạt 119 ca, bao gồm kiểm phép cắt và kiểm ngữ cảnh đọc lại qua mock gateway.

Chẩn đoán 0.44.0 chạy với `-n 2`, mất 123,9 giây, dùng 11 yêu cầu và 63.732 token, ghi hai timeout và 0 lỗi 429. Phiếu `s0104` đạt 1. Phiếu `s0102` đạt 0 vì tên người nộp sai ở phiếu `0321`, trong khi ngoại lệ của biến thể này chỉ áp dụng cho `0319`. Yêu cầu chọn vùng ảnh ở lượt đối soát bị timeout, sau đó agent đọc lại CSV. Lỗi tên được ghi lại theo yêu cầu cập nhật của Goal. [Điểm chẩn đoán 0.44.0](../../.harness-runs/local/documents-v044-diagnosis/score.json) · [Trajectory phiếu s0102](../../.harness-runs/local/documents-v044-diagnosis/jobs/public/d4.hoa-don-viet-tay.s0102__CMpoREZ/agent/trajectory.json)

Điểm gộp 0.44.0 là 6/8. Phiếu `s0100` vẫn đọc `0481` thành `0451` sau khi chạy lại. Bản 0.45.0 mở trước một ảnh viết tay và đưa từng ảnh mới vào lượt chép riêng. Trial `s0100` đọc đúng hai mã, lý do và tên, còn sai số tiền ở phiếu `0480`. Trajectory cho thấy agent đã ghi bản chép cho ảnh thứ hai trước khi nhìn thấy ảnh rồi xử lý như một phiếu trùng. Trial mất 127,3 giây, dùng 14 yêu cầu và 127.593 token, ghi 0 timeout và 0 lỗi 429. [Điểm gộp 0.44.0](../../.harness-runs/local/documents-v044-combined/score.json) · [Lượt 0.45.0](../../.harness-runs/local/documents-v045-receipt/score.json)

0.46.0 theo dõi ảnh viết tay đã mở, từ chối bản chép dẫn ảnh chưa xem và nhắc mở nguồn còn thiếu. Một ảnh mới vẫn được chép sau khi agent đã tạo bản đầu ra. Kiểm thử bao phủ việc mỗi lượt nhận một ảnh viết tay và bản chép ảnh chưa xem không được lưu. Hai lượt `s0100` sửa được mã và số tiền nhưng còn lỗi ở lý do nộp. [Lượt chạy song song](../../.harness-runs/local/documents-v046-receipts/score.json) · [Lượt chạy lại riêng](../../.harness-runs/local/documents-v046-receipt-retry/score.json)

0.47.0 yêu cầu giữ đủ từng từ ở phần lý do và đối chiếu lại nét, dấu, ngữ cảnh nghiệp vụ khi lần đọc đầu cho một cụm khó hiểu. Agent đọc lại vùng chữ, sửa CSV và mở lại tệp. Phiếu `s0100` đạt 1 trong 99,5 giây với 8 yêu cầu, 0 timeout và 0 lỗi 429. Kiểm thử chạy qua 119 ca harness và 32 ca bộ chấm. [Lượt kiểm tra 0.47.0](../../.harness-runs/local/documents-v047-receipt/score.json)

### Xác nhận 8/8 trên 0.47.0

Hai job có cùng SHA-256 mã agent `b78ebd95a179fbd9046712a56cf89f0712d3b06c1eb3dbf06000e770e8da2958`, trùng với mã trong `src/personal_harness`. Cả hai dùng V Swift mặc định, V Pro bổ trợ, cho phép chuyển giữa ba model VNPT theo hạn mức và tối đa 24 yêu cầu mỗi task. Báo cáo gộp bằng `--latest-completed` giữ đủ tám trial của 0.47.0. Baseline và báo cáo gộp có cùng checksum bộ chấm, quy tắc tài liệu và manifest ground truth. [Điểm baseline](../../.harness-runs/local/documents-v040-baseline/score.json) · [Điểm gộp 0.47.0](../../.harness-runs/local/documents-v047-combined/score.json)

| Task | Baseline 0.40.0 | Final 0.47.0 | Pha agent baseline (giây) | Pha agent final (giây) |
| --- | ---: | ---: | ---: | ---: |
| `d4.tim-hoa-don.s0100` | 1 | 1 | 193,8 | 256,7 |
| `d4.tong-theo-cua-hang.s0104` | 1 | 1 | 183,9 | 79,7 |
| `d4.hoa-don-viet-tay.s0100` | 1 | 1 | 51,2 | 99,5 |
| `d4.hoa-don-viet-tay.s0102` | 0 | 1 | 305,6 | 143,1 |
| `d4.hoa-don-viet-tay.s0104` | 0 | 1 | 177,0 | 91,4 |
| `d4.tra-danh-sach.s0102` | 1 | 1 | 31,5 | 40,1 |
| `d4.trich-cong-van.s0100` | 1 | 1 | 92,6 | 97,7 |
| `d4.trich-cong-van.s0101` | 1 | 1 | 228,9 | 114,5 |
| **Tỷ lệ đạt** | **6/8 (75%)** | **8/8 (100%)** | | |

| Model | Yêu cầu baseline | Token baseline | Timeout baseline | Yêu cầu final | Token final | Timeout final |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| V Flash | 40 | 387.622 | 1 | 5 | 58.259 | 0 |
| V Swift | 52 | 479.552 | 1 | 30 | 255.589 | 0 |
| V Pro | 32 | 278.392 | 5 | 26 | 207.887 | 1 |
| **Tổng** | **124** | **1.145.566** | **7** | **61** | **521.735** | **1** |

Job cuối chạy riêng `s0100` với `-n 1` trong 118,8 giây và chạy bảy task còn lại với `-n 2` trong 540,6 giây. Trung vị pha agent giảm từ 180,5 xuống 98,6 giây. Pha dài nhất là 256,7 giây. Final ghi một timeout, một lỗi kết nối và 0 lỗi 429. Tổng thời gian chờ cấp hạn mức là 0,1 giây, so với 62,7 giây ở baseline. Số token lấy từ phản hồi có trường usage. [Điểm job chạy riêng](../../.harness-runs/local/documents-v047-receipt/score.json) · [Điểm job bảy task](../../.harness-runs/local/documents-v047-remaining/score.json)

Kiểm thử harness bao phủ các nhánh đọc tệp cũ, đọc theo nhóm, đọc từng ảnh viết tay, timeout và luồng web/desktop. Kiểm thử trong image Track 2 xác nhận phép cắt theo tọa độ gốc, thước X11 dùng chung và phần ảnh trên/dưới có chồng lấn. Các kiểm tra tích hợp này bao phủ thay đổi dùng chung. Hồi quy ngoài Goal dùng artifact K27 cho hàm so nguồn trên host. Mức ổn định khi lặp job và hiệu quả nhận dạng trên các ảnh ngoài K28–K32 chưa được xác nhận. Các lượt chẩn đoán thay đổi cách cấp ảnh và bước đối soát, giữ cấu hình model của baseline. Kết quả đo vì vậy dùng để đánh giá luồng xử lý và chưa đủ để quy khác biệt cho model, nên Goal này giữ cấu hình routing và không dùng kết quả đối chứng model cũ.

### Lỗi nhận dạng tên để xử lý riêng

Theo yêu cầu cập nhật, lỗi chỉ ở trường tên được ghi lại để đối chiếu khi tối ưu nhận dạng tên. Điểm local vẫn tính theo rubric với hai ngoại lệ `nguoi_nop` ở phiếu `0319` và `0570` như mô tả trong `PUBLIC_TASKS.md`. Cả ba phiếu từng đọc sai tên trong bảng dưới có tên khớp ground truth ở lượt 0.47.0.

Đối chiếu thêm hai tên được miễn chấm trong CSV cuối. Phiếu `0319` ghi `Phạm Đình Mười`, còn ground truth ghi `Phạm Đinh Mười`. Phiếu `0570` ghi `Phạm Đình Mười`, khớp ground truth. Cả sáu tên được chấm của K30 đều khớp. Nếu tính cả hai trường được miễn, CSV cuối khớp 7/8 tên. [Điểm gộp 0.47.0](../../.harness-runs/local/documents-v047-combined/score.json)

| Task | Ảnh nguồn | Phiếu | Lỗi cần kiểm tra lại |
| --- | --- | --- | --- |
| `d4.hoa-don-viet-tay.s0102` | [IMG_20260210_1977.png](../../kit/tasks/public/d4.hoa-don-viet-tay.s0102/environment/files/phieu_thu/IMG_20260210_1977.png) | `0321` | `nguoi_nop` đọc chữ `Ngọc` thành `Nga`. Các trường còn lại của phiếu khớp ground truth trên 0.44.0. |
| `d4.hoa-don-viet-tay.s0100` | [IMG_20260120_4794.png](../../kit/tasks/public/d4.hoa-don-viet-tay.s0100/environment/files/phieu_thu/IMG_20260120_4794.png) | `0480` | Bản chép đầu đọc `Minh`. Bản chép vùng phóng to và CSV ở lượt xác minh đầu ghi `Ninh`. [Trajectory](../../.harness-runs/local/documents-v044-remaining/jobs/public/d4.hoa-don-viet-tay.s0100__kkU6H75/agent/trajectory.json) |
| `d4.hoa-don-viet-tay.s0104` | [IMG_20260426_8826.png](../../kit/tasks/public/d4.hoa-don-viet-tay.s0104/environment/files/phieu_thu/IMG_20260426_8826.png) | `0569` | Trên 0.46.0, CSV ghi `Lê Thị Ngà Anh` thay vì `Lê Thị Ngọc Anh`. Các trường khác khớp rubric. [Điểm lượt 0.46.0](../../.harness-runs/local/documents-v046-receipts/score.json) |

### Tái lập

Các lệnh chạy từ gốc repo bằng Python của Track 2 trong WSL. Cấu hình chấm điểm dùng V Swift mặc định, V Pro bổ trợ, ba model khả dụng qua gateway và tối đa 24 yêu cầu. Tham số `--agent-source` lấy đúng snapshot đã đo. Lệnh `local score` tổng hợp các trial đã chạy.

```bash
receipt=(--task d4.hoa-don-viet-tay.s0100)
remaining=(
  --task d4.tim-hoa-don.s0100 --task d4.tong-theo-cua-hang.s0104
  --task d4.tra-danh-sach.s0102
  --task d4.trich-cong-van.s0100 --task d4.trich-cong-van.s0101
  --task d4.hoa-don-viet-tay.s0102 --task d4.hoa-don-viet-tay.s0104
)
tasks=("${receipt[@]}" "${remaining[@]}")
baseline=.harness-runs/local/documents-v040-baseline/agent-src/personal_harness
agent=.harness-runs/local/documents-v047-receipt/agent-src/personal_harness
options=(--ak max_turns=24 --ak specialist_model=vnptai-hackathon-2026/v-pro)

python local_eval/track2 local run -n 2 --name documents-baseline-repro \
  --agent-source "$baseline" "${options[@]}" "${tasks[@]}"
python local_eval/track2 local run -n 1 --name documents-receipt-repro \
  --agent-source "$agent" "${options[@]}" "${receipt[@]}"
python local_eval/track2 local run -n 2 --name documents-remaining-repro \
  --agent-source "$agent" "${options[@]}" "${remaining[@]}"
python local_eval/track2 local score --latest-completed --name documents-score-repro \
  --job .harness-runs/local/documents-v047-receipt/jobs/public \
  --job .harness-runs/local/documents-v047-remaining/jobs/public "${tasks[@]}"

PYTHONPATH=src python -m unittest discover -s tests
python -m unittest discover -s local_eval
```

Tệp harness đã đổi gồm `src/personal_harness/minimal_harness.py`, `src/personal_harness/container_reader.py`, `src/personal_harness/file_tools.py` và `src/personal_harness/tool_runtime.py`. Bộ chấm gồm `local_eval/documents.py`, `local_eval/scoring.py` và `local_eval/track2`. Kiểm thử nằm ở `local_eval/test_documents.py`, `local_eval/test_cli.py`, `tests/test_agent_runtime.py`, `tests/test_approval_workflows.py` và `tests/test_document_reader.py`. Tài liệu cập nhật gồm `README.md`, `local_eval/README.md` và `EXPERIMENT.md`.

## 2026-12-26 · Xử lý bảng tính K23–K27

Phạm vi gồm 10 task, hai biến thể cho mỗi họ. Điểm đối chiếu workbook theo giá trị và kiểu ô, thứ tự dòng, vùng gộp và các sheet nguồn. Bảng lương được so theo mã nhân viên, yêu cầu ô tiền là số nguyên đã lưu và kiểm SHA-256 của tệp chấm công. Đối chiếu workbook tham chiếu với đầu vào xác nhận các thay đổi nằm trong vùng cho phép ở tám task cập nhật và tệp chấm công nguyên vẹn ở hai task lương. [Kiểm tra tệp tham chiếu](../../.harness-runs/local/spreadsheets-reference-final-rubric/score.json)

Bộ chấm chạy trên host. Kiểm thử dùng workbook đúng, sai, thiếu, công thức có giá trị đã lưu và thứ tự nhân viên tương đương. Lượt kiểm tra riêng với Docker và LibreOffice xác nhận công thức đúng được chấp nhận và công thức sai bị phát hiện ở đúng ô. Chấm lại một artifact cập nhật giá từ job đã có vẫn đạt 1. [Hồi quy bộ chấm](../../.harness-runs/local/spreadsheets-host-regression/score.json)

Baseline 0.37.0 đạt **7/10**. Job chạy với `-n 2`, V Swift khởi đầu, V Pro bổ trợ, cho phép chuyển giữa ba model của gateway và tối đa 24 yêu cầu mỗi task. Mã agent có SHA-256 `21ccfe69a84f635e7a72deb79ff8e646df9f084ab13e7009ff31071ca76c145c`. Job mất 27 phút 19 giây. Trung vị pha agent là 245,0 giây, pha dài nhất 530,3 giây. Có 157 yêu cầu, 3.408.067 token, 5 timeout, 0 lỗi 429 và tổng 1.195,7 giây chờ hạn mức qua các trial. [Job baseline](../../.harness-runs/local/spreadsheets-baseline/score.json) · [Baseline chấm lại](../../.harness-runs/local/spreadsheets-baseline-rescore/score.json)

| Task | Điểm 0.37.0 | Điểm 0.40.0 | Pha agent 0.37.0 (giây) | Pha agent 0.40.0 (giây) | Trial 0.40.0 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `d2.bang-cong-luong.s0100` | 0 | 1 | 83,3 | 154,5 | 1 |
| `d2.bang-cong-luong.s0101` | 1 | 1 | 528,2 | 496,7 | 1 |
| `d2.cong-theo-thang.s0100` | 0 | 1 | 528,6 | 339,0 | 2 |
| `d2.cong-theo-thang.s0101` | 1 | 1 | 231,3 | 213,5 | 1 |
| `d2.dien-gia-tri.s0100` | 1 | 1 | 222,4 | 144,1 | 1 |
| `d2.dien-gia-tri.s0101` | 1 | 1 | 258,7 | 62,6 | 1 |
| `d2.max-theo-nhom.s0100` | 1 | 1 | 530,3 | 449,1 | 2 |
| `d2.max-theo-nhom.s0101` | 0 | 1 | 528,2 | 391,9 | 1 |
| `d2.tach-thanh-dong.s0100` | 1 | 1 | 106,3 | 140,9 | 1 |
| `d2.tach-thanh-dong.s0101` | 1 | 1 | 42,4 | 114,8 | 2 |
| **Tỷ lệ đạt** | **70%** | **100%** | | | |

- Lương `s0100` thiếu tiền phạt đi muộn ở 9 nhân viên. Agent đọc vùng đầu của bảng rộng 38 cột rồi gán khoản này bằng 0. Tệp chấm công gốc vẫn khớp. [Trajectory](../../.harness-runs/local/spreadsheets-baseline/jobs/public/d2.bang-cong-luong.s0100__Fk48LKS/agent/trajectory.json)
- Cộng theo tháng `s0100` cộng nhầm một khoản ở C3. Agent phát hiện nhánh xử lý ghi chú sai và chạy các script thử trong `/tmp`. Workbook đã lưu vẫn chứa tổng cũ khi hết ngân sách pha agent. [Trajectory](../../.harness-runs/local/spreadsheets-baseline/jobs/public/d2.cong-theo-thang.s0100__yhQ6tfG/agent/trajectory.json)
- Cực đại theo nhóm `s0101` sai bốn ô ở cột đích. Agent dành những lượt cuối để kiểm các dòng điều chỉnh và sáp nhập. Workbook vẫn chọn sai dòng cực đại cho hai nhóm khi thời gian còn lại không đủ để gateway cấp yêu cầu mới. [Trajectory](../../.harness-runs/local/spreadsheets-baseline/jobs/public/d2.max-theo-nhom.s0101__YmY2siN/agent/trajectory.json)

0.38.0 đọc trước cấu trúc các workbook được nêu trong đề và PDF quy định ở luồng xuất XLSX. Tổng quan có tên sheet, kích thước, mẫu các dòng đầu và vị trí cột ngoài cùng. Prompt dành cho workbook yêu cầu đọc cụm ghi chú khác nhau trước khi phân loại, kiểm từng bước nối và tổng hợp, rồi chạy script qua `write_outputs` để lưu và mở lại tệp. Khi đối soát phát hiện lỗi, prompt yêu cầu sửa script chính và ghi lại workbook ngay. Ngân sách ký tự kết quả công cụ của luồng XLSX là 12.000. Kiểm thử harness qua 110 ca và kiểm thử bộ chấm qua 27 ca.

0.38.0 đạt **3/4** ở job chẩn đoán, gồm lương `s0101`, cộng theo tháng `s0100` và cực đại theo nhóm `s0101`. Job mất 15 phút 31 giây với `-n 2`. Có 81 yêu cầu, 1.900.484 token, 579,3 giây chờ hạn mức, 0 lỗi 429 và 3 timeout trên V Pro. Lương `s0100` đã tính đúng khấu trừ, nhưng còn sai tiền làm thêm của ba nhân viên. Script cuối đọc đúng cột ngày và dùng nhầm giá trị trả về của `date.weekday()` khi chọn hệ số cuối tuần. Tổng quan của phiên bản này cũng cắt chú giải khi workbook thiếu thông tin kích thước gốc. [Điểm 0.38.0](../../.harness-runs/local/spreadsheets-v038-diagnosis/score.json) · [Trajectory lương tháng 1](../../.harness-runs/local/spreadsheets-v038-diagnosis/jobs/public/d2.bang-cong-luong.s0100__6RQtn5c/agent/trajectory.json)

0.39.0 suy ra chiều rộng mẫu từ các dòng thực đọc khi workbook thiếu thông tin kích thước. Sheet chú giải hẹp giữ được đoạn mô tả dài hơn. Agent được nhắc lấy ngày từ tiêu đề, kiểm ngày thường và cuối tuần, dùng đúng quy tắc làm tròn và tạo workbook mới khi đầu ra chưa tồn tại. Tổng quan tự gom các giá trị văn bản khác nhau theo cột ghi chú hoặc trạng thái, kèm lần xuất hiện đầu và số dòng, để agent nhìn thấy cả các cụm phủ định trước khi viết bộ lọc. Kiểm tra trên đầu vào thật xác nhận hồ sơ văn bản chứa đủ 7–17 cụm ở sáu workbook có cột liên quan. Bộ kiểm thử đạt 112 ca harness và 27 ca bộ chấm.

Job lương 0.39.0 đạt **1/2**, chạy 6 phút 6 giây với `-n 2`, 33 yêu cầu, 764.380 token, 111,3 giây chờ hạn mức, 1 timeout và 0 lỗi 429. Lượt `s0101` giảm xuống 348,8 giây. Lượt `s0100` kết thúc trong 120,8 giây sau khi kiểm cấu trúc workbook, nhưng dùng một nhãn ngày duy nhất để lọc cả ngày lễ và ngày trong tuần, khiến ngày lễ trong tuần bị loại khỏi lương theo công. Script cũng bỏ hệ số thử việc ở hai dòng. [Điểm 0.39.0](../../.harness-runs/local/spreadsheets-v039-payroll/score.json) · [Trajectory](../../.harness-runs/local/spreadsheets-v039-payroll/jobs/public/d2.bang-cong-luong.s0100__KvpqZLR/agent/trajectory.json)

0.40.0 yêu cầu đối soát workbook bằng một lệnh thực thi khi đã có tệp đích. Lệnh kiểm lại một bản ghi chịu tác động của mỗi quy tắc, tách các thuộc tính có thể cùng đúng và so với giá trị đã lưu. Kiểm thử mock gateway xác nhận yêu cầu review chọn công cụ thực thi. Bộ kiểm thử harness đạt 113 ca.

Lượt lương `s0100` đạt 1 trên 0.40.0 với `-n 1`. Pha agent mất 154,5 giây. Agent đã ghi workbook đúng trước khi pha review gặp một timeout và hai lỗi máy chủ gateway. Bộ chấm sau đó đối chiếu đủ các dòng của workbook và xác nhận tệp chấm công gốc nguyên vẹn. Lượt này dùng 8 yêu cầu, 54.796 token gateway báo lại, 0 lỗi 429 và 0,005 giây chờ cấp hạn mức. [Điểm lương 0.40.0](../../.harness-runs/local/spreadsheets-v040-payroll/score.json)

Job chín task còn lại dùng đúng snapshot đó với `-n 2`. Điểm gộp lượt đầu là **7/10**, với 121 yêu cầu, 2.337.702 token, 4 timeout, 2 lỗi máy chủ gateway và 1 lỗi 429. Agent chờ lại 60 giây sau lỗi 429 ở task cộng theo tháng `s0101` và task đạt 1. Tổng thời gian chờ cấp hạn mức của 10 trial là 685,6 giây. [Điểm lượt đầu 0.40.0](../../.harness-runs/local/spreadsheets-v040-first-score/score.json)

- Cộng theo tháng `s0100` còn sai C3. Ghi chú của khoản chi bị cộng nhầm có trong 13 cụm văn bản đã đọc, nhưng bộ lọc dựa vào cụm cố định đã bỏ sót nghĩa của nó. Lệnh review đọc lại bảng đã lưu mà không kiểm khoản này. [Trajectory](../../.harness-runs/local/spreadsheets-v040-remaining/jobs/public/d2.cong-theo-thang.s0100__tUc4PVD/agent/trajectory.json)
- Cực đại theo nhóm `s0100` tính đúng tám dòng cực đại trong một lệnh đối soát muộn. Lệnh đó chỉ in giá trị. Artifact vẫn giữ sáu ô sai từ lần ghi trước. [Trajectory](../../.harness-runs/local/spreadsheets-v040-remaining/jobs/public/d2.max-theo-nhom.s0100__i5VZ7V7/agent/trajectory.json)
- Tách thành dòng `s0101` ghi đủ số dòng, nhưng đưa các dòng rỗng của nhân viên xuống cuối danh sách, làm sai thứ tự. [Trajectory](../../.harness-runs/local/spreadsheets-v040-remaining/jobs/public/d2.tach-thanh-dong.s0101__htUwngE/agent/trajectory.json)

### Xác nhận 10/10 trên 0.40.0

Chạy lại riêng ba task lỗi trong một job tuần tự. Cả ba đạt 1. Lượt cộng theo tháng sửa cách nhận diện khoản ứng chưa quyết toán và lưu lại tổng. Lượt cực đại sửa thứ tự so sánh tháng qua năm và ghi lại các ô cực đại. Lượt tách dòng ghi dòng trống của nhân viên ngay tại vị trí tương ứng. Cả ba job dùng cùng SHA-256 mã agent `0f137e9742f8ce26e97d20ed5a1acadfe1e82edbd462d78749b597e33fc2db2d`, cấu hình gateway và tùy chọn agent. Báo cáo gộp dùng `--latest-completed` và giữ 13 lượt, trong đó có ba lượt sai ban đầu. [Job chạy lại](../../.harness-runs/local/spreadsheets-v040-retry/score.json) · [Điểm cuối 10/10](../../.harness-runs/local/spreadsheets-v040-final/score.json)

Baseline chấm lại và báo cáo cuối dùng cùng SHA-256 manifest ground truth `69a0ad33dc15c41d64bec0cea94f45cfd93f3313d2d837a0946c6be7edb05a68`, bộ chấm `618c7979b529d89398e413068088df67b384fde1858f684c80a62174e8abb44a` và rubric XLSX `a61d4059e6f9321f47df78753665bd65971385b7ea1f8b773a345515269e930b`. Mỗi trial khớp checksum task tham chiếu và có manifest thu artifact, tệp đầu ra cùng trajectory riêng.

| Phạm vi đo | Trial | Yêu cầu | Token vào và ra | Timeout | 429 | Chờ hạn mức (giây) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 10 | 157 | 3.408.067 | 5 | 0 | 1.195,7 |
| 0.40.0 · các lượt dùng để chấm | 10 | 138 | 2.812.939 | 4 | 1 | 635,5 |
| 0.40.0 · mọi lượt kể cả ba lượt sai | 13 | 175 | 3.558.372 | 5 | 1 | 874,1 |

| Model | Yêu cầu baseline | Token baseline | Timeout baseline | Yêu cầu 0.40.0 | Token 0.40.0 | Timeout 0.40.0 | 429 ở 0.40.0 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V Flash | 56 | 1.411.167 | 2 | 59 | 1.483.423 | 1 | 0 |
| V Swift | 71 | 1.194.885 | 0 | 83 | 1.335.446 | 1 | 0 |
| V Pro | 30 | 802.015 | 3 | 33 | 739.503 | 3 | 1 |

Bảng theo model tính toàn bộ 13 lượt 0.40.0. Ba job lần lượt mất 3 phút 4 giây, 19 phút 13 giây và 16 phút 6 giây, với concurrency lần lượt 1, 2 và 1. Các lượt được chọn có trung vị pha agent 184,0 giây và pha dài nhất 496,7 giây. Pha dài nhất tính cả lượt sai là 530,1 giây. Ngoài timeout và 429, 0.40.0 ghi hai lỗi máy chủ và một lỗi kết nối. Bộ số liệu token lấy từ usage do gateway trả. Lịch sử một lượt ghi 429 với backoff 60 giây. Harness dùng timeout theo từng yêu cầu và kiểm thời gian còn lại trước khi thử lại trong ngân sách 600 giây.

Luồng mới áp dụng khi đề nêu workbook đầu vào và các tệp đích XLSX/XLSM, ở tác vụ tệp cục bộ. Bộ kiểm thử chung kiểm còn tương thích với nhánh desktop, web và JSON, đồng thời kiểm riêng cách đọc cột cuối, sheet thiếu kích thước, mẫu ghi chú và chọn công cụ đối soát sau khi lưu. Hồi quy bộ chấm dùng artifact cập nhật giá hiện có. Mức ổn định trên dữ liệu ngoài K23–K27 và tỷ lệ đạt khi chỉ chạy một lần vẫn chưa được xác minh bằng Harbor. Các lỗi quan sát được liên quan đến cấu trúc workbook, cách áp quy tắc và thời điểm ghi tệp. Cấu hình routing giữ nguyên, vì vậy không chạy hay dùng lại đối chứng pin từng model.

Tệp thay đổi gồm `src/personal_harness/container_reader.py`, `src/personal_harness/file_tools.py`, `src/personal_harness/minimal_harness.py`, `local_eval/spreadsheets.py`, `local_eval/scoring.py`, `local_eval/track2`, `local_eval/test_spreadsheets.py`, `local_eval/test_cli.py`, `tests/test_document_reader.py`, `tests/test_agent_runtime.py`, `README.md`, `local_eval/README.md` và `EXPERIMENT.md`.

Chạy từ gốc repo trong WSL bằng Python của Track 2 có các thư viện chấm XLSX. Dùng cấu hình đội với V Swift đứng đầu `VNPTAI_MODELS` và cả ba model được bật. Các lệnh `local run` tạo trial mới. Lệnh `local score` bên dưới chấm lại đúng các artifact đã xác nhận.

```bash
tasks=(
  --task d2.bang-cong-luong.s0100 --task d2.bang-cong-luong.s0101
  --task d2.cong-theo-thang.s0100 --task d2.cong-theo-thang.s0101
  --task d2.dien-gia-tri.s0100 --task d2.dien-gia-tri.s0101
  --task d2.max-theo-nhom.s0100 --task d2.max-theo-nhom.s0101
  --task d2.tach-thanh-dong.s0100 --task d2.tach-thanh-dong.s0101
)
python local_eval/track2 local run -n 2 --name spreadsheets-baseline-repro \
  --agent-source .harness-runs/local/spreadsheets-baseline/agent-src/personal_harness "${tasks[@]}"
python local_eval/track2 local score --name spreadsheets-baseline-rescore-repro \
  --job .harness-runs/local/spreadsheets-baseline/jobs/public "${tasks[@]}"

agent=.harness-runs/local/spreadsheets-v040-payroll/agent-src/personal_harness
options=(--ak max_turns=24 --ak specialist_model=vnptai-hackathon-2026/v-pro)
python local_eval/track2 local run -n 1 --name spreadsheets-v040-payroll-repro \
  --agent-source "$agent" "${options[@]}" --task d2.bang-cong-luong.s0100
python local_eval/track2 local run -n 2 --name spreadsheets-v040-remaining-repro \
  --agent-source "$agent" "${options[@]}" "${tasks[@]:2}"
python local_eval/track2 local run -n 1 --name spreadsheets-v040-retry-repro \
  --agent-source "$agent" "${options[@]}" \
  --task d2.cong-theo-thang.s0100 --task d2.max-theo-nhom.s0100 --task d2.tach-thanh-dong.s0101
python local_eval/track2 local score --latest-completed --name spreadsheets-v040-final-repro \
  --job .harness-runs/local/spreadsheets-v040-payroll/jobs/public \
  --job .harness-runs/local/spreadsheets-v040-remaining/jobs/public \
  --job .harness-runs/local/spreadsheets-v040-retry/jobs/public "${tasks[@]}"

PYTHONPATH=src python -m unittest discover -s tests
python -m unittest discover -s local_eval
```

## 2026-12-26 · Desktop ảo K10–K13

Baseline MinimalAgent 0.26.0 đạt **0/8**. Cả tám trial đã chấm từ artifact với `-n 2`, `max_turns=32`, V Swift do gateway cấp ban đầu và cho phép chuyển model theo hạn mức. Job mất 29 phút 47 giây, trung vị pha agent 350,1 giây, pha dài nhất 532,9 giây. SHA-256 mã agent là `53e861e7d9535a7e7375824d6f8febef945187638531d1a63021acf2f87b5dd8`. Báo cáo chấm lại nhận diện được cả hai tên thư mục K12 bị rút gọn. [Baseline score.json](../../.harness-runs/local/desktop-v026-baseline-rescore/score.json)

| Task | Điểm baseline | Pha agent baseline (giây) | Yêu cầu baseline | Điểm chẩn đoán 0.31.0 |
| --- | ---: | ---: | ---: | ---: |
| `d6.duyet-nghi-phep.s0100` | 0 | 387,7 | 32 | — |
| `d6.duyet-nghi-phep.s0102` | 0 | 532,9 | 28 | 0 |
| `d6.han-muc-cong-no.s0100` | 0 | 312,5 | 32 | — |
| `d6.han-muc-cong-no.s0113` | 0 | 530,7 | 28 | 0 |
| `d5.cap-nhat-thong-tin-khach.s0100` | 0 | 281,0 | 32 | — |
| `d5.cap-nhat-thong-tin-khach.s0102` | 0 | 397,4 | 32 | 0 |
| `d5.chon-nha-cung-cap.s0101` | 0 | 262,6 | 32 | 0 |
| `d5.chon-nha-cung-cap.s0103` | 0 | 197,4 | 32 | — |

| Model ở baseline | Yêu cầu | Token vào và ra | Timeout |
| --- | ---: | ---: | ---: |
| V Flash | 103 | 1.384.715 | 1 |
| V Swift | 100 | 1.106.688 | 5 |
| V Pro | 45 | 598.942 | 5 |

Baseline có 2 lỗi 429 và tổng 1.032,5 giây chờ cấp hạn mức, gồm các khoảng chờ đồng thời. K12 và K13 chỉ khai báo URL gốc và tệp token, khiến 0.26.0 bỏ qua công cụ desktop và không lưu được thay đổi. K10 có lỗi thiếu tọa độ, lệnh `wait` chưa hỗ trợ và HTTP 400 khi dùng `minus`. K11 `s0100` gọi 20 lượt `run_shell` và không lưu quyết định. K11 `s0113` gặp 6 timeout, với ước tính đầu vào và đầu ra khoảng 27.512–33.423 token cho các yêu cầu bị timeout. [K12](../../.harness-runs/local/desktop-v026-baseline/jobs/public/d5.cap-nhat-thong-tin-khach.s010__JM5JNrn/agent/trajectory.json) · [K10](../../.harness-runs/local/desktop-v026-baseline/jobs/public/d6.duyet-nghi-phep.s0102__W4qbhWk/agent/trajectory.json) · [K11](../../.harness-runs/local/desktop-v026-baseline/jobs/public/d6.han-muc-cong-no.s0113__ZLdFh2K/agent/trajectory.json)

0.27.0 nhận diện mô tả desktop có URL gốc và token, giữ ảnh để đọc lại trong container, hỗ trợ lô đến 12 thao tác có chờ và chuẩn hóa phím, trả tọa độ OCR cho ảnh cắt và giảm ngữ cảnh hình ảnh đã cũ. Prompt yêu cầu kiểm chứng bản ghi, đọc lại trạng thái và ghi báo cáo sớm. Nhánh gọi gateway, lựa chọn model và giới hạn 600 giây giữ theo cấu hình baseline.

Lượt chẩn đoán 0.27.0 với một biến thể mỗi nhóm đạt **0/4**, chạy `-n 2`, `max_turns=32` trong 14 phút 6 giây. K12 `s0102` có JSON đúng, hai thư và hai lượt đóng yêu cầu còn thiếu. K13 `s0101` ở lại màn hình PDF nhiều lượt. K11 `s0113` mở các đơn đã giao từ danh sách chung trong khi giao diện có liên kết tới hàng đợi duyệt. K10 `s0102` dùng nhiều lệnh shell cho từng thao tác và chưa ghi báo cáo. Tổng 128 yêu cầu, 1.756.641 token, 1 timeout V Pro, 0 lỗi 429 và 342,7 giây chờ cấp hạn mức. [Điểm chẩn đoán](../../.harness-runs/local/desktop-v027-diagnosis/score.json) · [K12](../../.harness-runs/local/desktop-v027-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__qnWJQSY/agent/trajectory.json) · [K11](../../.harness-runs/local/desktop-v027-diagnosis/jobs/public/d6.han-muc-cong-no.s0113__P6ymEhN/agent/trajectory.json)

0.28.0 thêm thao tác quay lại và bấm theo nhãn OCR duy nhất, phát hiện màn hình giữ nguyên sau thao tác và ngăn phát lại cùng lô trên màn hình đó. Agent chọn công cụ desktop ở lượt đầu, ưu tiên hàng đợi hoặc bộ lọc phù hợp với đề và xử lý sớm từng bản ghi độc lập đã xác minh. Kiểm thử cục bộ đạt 72 ca harness và 21 ca bộ chấm. Các ca mới mô phỏng giao thức desktop HTTP, tọa độ OCR sau cắt ảnh, lần bấm lặp trong vòng gọi model và tên trial Harbor bị cắt.

Ba lượt đối chứng `d5.chon-nha-cung-cap.s0101` dùng 0.28.0 cùng SHA-256 `cb67ac1c2459d1c277ff99e36610f5d484a0bdc5598525ed1383bc5a80dfeb83`, `-n 1`, `max_turns=32` và pin model riêng từng lượt. Các lượt dùng cùng bộ chấm và ground truth.

| Model | Điểm | Pha agent (giây) | Yêu cầu | Token vào và ra | Chờ hạn mức (giây) | 429 | Timeout |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [V Flash](../../.harness-runs/local/desktop-v028-matrix-v-flash/score.json) | 0 | 350,2 | 32 | 296.430 | 88,5 | 0 | 0 |
| [V Swift](../../.harness-runs/local/desktop-v028-matrix-v-swift/score.json) | 0 | 528,4 | 30 | 435.495 | 373,7 | 0 | 0 |
| [V Pro](../../.harness-runs/local/desktop-v028-matrix-v-pro/score.json) | 0 | 525,5 | 25 | 327.642 | 314,9 | 0 | 0 |

Container của V Flash không cài được OCR dù cùng cấu hình mã. V Swift và V Pro mở được thư và tài liệu, sau đó hết ngân sách chờ cấp hạn mức khi còn thiếu thư gửi và báo cáo. Kết quả chưa xác nhận model nào cải thiện điểm. Giữ cách chọn model mặc định để đánh giá các sửa đổi giao diện ở 0.29.0.

0.29.0 chuẩn bị OCR tiếng Anh trước, sau đó nạp tiếng Việt trong thời gian còn lại. Lệnh bấm theo nhãn chấp nhận một lỗi ký tự OCR cho cụm chữ dài khi có đúng một vị trí và giữ nguyên đối chiếu chính xác với chuỗi chứa chữ số. Agent có thể chụp hai ảnh giữa lô và xem lại ảnh gốc sau đó. Với đề chỉ có dịch vụ desktop và đầu ra JSON, agent dùng công cụ desktop, lưu bản chép từ ảnh và ghi bằng `build_json`. Lượt thao tác thông thường đặt tối đa 4.096 token, dựa trên số token đầu ra quan sát được ở 0.27.0 và 0.28.0. Lượt phục hồi sau khi phản hồi bị cắt có thể dùng giới hạn 8.192. Kiểm thử đạt 75 ca harness và 21 ca bộ chấm, gồm ảnh giữa lô, giữ lại ảnh khi thao tác lỗi, sửa một ký tự OCR và định tuyến công cụ cho quy trình desktop có báo cáo JSON.

0.29.0 đạt **0/4** với `-n 2` và `max_turns=32`. Bốn lượt có thao tác desktop và tệp JSON. K12 `s0102` ghi đúng báo cáo, còn trạng thái ứng dụng thiếu các thay đổi. K13 `s0101` đúng nhà cung cấp và tổng giá trị, nhưng thêm một báo giá hợp lệ vào `bi_loai` và chưa gửi thư. K10 và K11 thiếu quyết định đã lưu. Job mất 16 phút 3 giây, dùng 128 yêu cầu và 2.103.290 token, có 6 timeout, 0 lỗi 429 và 597,3 giây chờ hạn mức. [Điểm 0.29.0](../../.harness-runs/local/desktop-v029-diagnosis/score.json)

0.30.0 giữ lại đường dẫn và nhãn tiêu đề của các ảnh desktop cũ để rút nhỏ ngữ cảnh, đồng thời loại lượt chụp trùng ở cuối lô. Công cụ trả các vị trí khớp khi nhãn trùng, cho giới hạn vùng tìm và chọn tab đã thấy theo số thứ tự. Các cụm được nhấn mạnh trong đề được đối chiếu với nhãn OCR đang hiển thị. Lượt chẩn đoán thử `max_turns=44` vì cả bốn trial 0.29.0 dừng ở mốc 32 trong khi pha agent vẫn dưới 600 giây. Khi tiến trình Harbor ngừng, K12 `s0102` và K13 `s0101` đã chấm ở 0 sau 409,0 và 357,1 giây. Hai trial K10 và K11 thiếu `result.json`. [Điểm chấm lại 0.30.0](../../.harness-runs/local/desktop-v030-diagnosis-rescore/score.json)

0.31.0 xác thực tọa độ theo kích thước ảnh, giữ tối đa ba ảnh giữa lô, đọc OCR phần thân khi trình duyệt mở PDF và giữ những kết quả đọc quy chế gần nhất trong ngữ cảnh. 0.32.0 giữ nguyên kích thước ảnh toàn màn hình để tọa độ trùng với ảnh, đưa thêm nhãn ở giữa khung hình vào kết quả OCR, hỗ trợ tìm chữ bằng Chromium và điền các ô liên tiếp theo thứ tự Tab. Kiểm thử cục bộ đạt 80 ca harness và 21 ca bộ chấm. Các ca mới kiểm tra chuỗi phím tìm và điền, giữ tiếng Việt và xuống dòng, từ chối bấm ngoài màn hình và giới hạn vùng điều khiển khi OCR trả nhiều vị trí.

0.31.0 đạt **0/4** trong 13 phút 55 giây với `-n 2` và `max_turns=44`. Bốn trial dùng đủ 44 yêu cầu, tổng 1.997.504 token và 368,5 giây chờ cấp hạn mức. Hai timeout đều trên V Flash, tổng lỗi 429 bằng 0. K12 `s0102` ghi đúng JSON. Snapshot của lượt này thiếu cả hai thư và hai lần đóng yêu cầu. K13 `s0101` trích được quy chế từ ảnh PDF nhưng bỏ sót báo giá và chưa gửi thư. [Điểm 0.31.0](../../.harness-runs/local/desktop-v031-diagnosis/score.json) · [K12](../../.harness-runs/local/desktop-v031-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__RL9nhxV/agent/trajectory.json) · [K13](../../.harness-runs/local/desktop-v031-diagnosis/jobs/public/d5.chon-nha-cung-cap.s0101__ArCPVFh/agent/trajectory.json)

0.32.0 đạt **0/4** trong 14 phút 16 giây với cùng bốn biến thể, `-n 2` và `max_turns=44`. Job dùng 176 yêu cầu, 1.972.494 token, 322,0 giây chờ, hai timeout và 0 lỗi 429. K12 vẫn ghi đúng JSON. K10 bấm nhiều lần vào tiêu đề bảng dù hàng đúng phòng ban đã có sẵn. K13 gặp lỗi tìm mã thư sau khi thu trình duyệt, trong khi OCR đọc đúng các mã đó ở mức phóng mặc định. [Điểm 0.32.0](../../.harness-runs/local/desktop-v032-diagnosis/score.json) · [K10](../../.harness-runs/local/desktop-v032-diagnosis/jobs/public/d6.duyet-nghi-phep.s0102__3p6iazS/agent/trajectory.json) · [K13](../../.harness-runs/local/desktop-v032-diagnosis/jobs/public/d5.chon-nha-cung-cap.s0101__bUL7VQB/agent/trajectory.json)

0.33.0 thêm `visit_links` để mở nhiều mục đã quan sát từ cùng một danh sách, chụp từng mục rồi kiểm lại nhãn danh sách trước khi mở mục tiếp theo. Khi OCR khó đọc nhãn, công cụ thử phóng to vùng tìm. Agent thấy các ô cùng hàng với nhãn khớp phạm vi đề và giữ kết quả đọc quy chế khi quay lại PDF. Lượt chẩn đoán có thể bật `desktop_trace_frames=true` để lưu một số ảnh vào thư mục log agent và đối chiếu trực quan với tọa độ trong trajectory. Kiểm thử cục bộ đạt 87 ca harness và 21 ca bộ chấm.

0.34.0 đưa thao tác đọc nhiều liên kết ra công cụ `inspect_visible_links` và nhận diện chữ gạch chân màu từ điểm ảnh bên trong khung OCR. Thử trực tiếp trên ảnh đầu lượt K13 xác nhận nhận diện được liên kết mã thư và loại được tiêu đề tĩnh. Ảnh thật cũng xác nhận hai kiểu bố cục cần hướng dẫn thêm cho agent. K12 cho chỉnh trạng thái ngay ở bảng rồi bấm Lưu. K13 có form soạn nằm dưới danh sách thư. Kiểm thử cục bộ đạt 88 ca harness và 21 ca bộ chấm. [Bảng trạng thái K12](../../.harness-runs/local/desktop-v033-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__HfHrNV6/agent/desktop-008-01-01.png) · [Hộp thư K13](../../.harness-runs/local/desktop-v033-diagnosis/jobs/public/d5.chon-nha-cung-cap.s0101__UBT3jXo/agent/desktop-initial.png)

0.34.0 đạt **0/4** với `-n 2` và `max_turns=56`. Job mất 18 phút 27 giây, dùng 224 yêu cầu, 2.797.765 token và 795,4 giây chờ cấp hạn mức. Có một lỗi kết nối API, 0 timeout và 0 lỗi 429. K10 `s0102` ghi đúng JSON và lưu một quyết định. Snapshot thiếu quyết định còn lại và phần cập nhật quỹ phép tương ứng. K12 `s0102` ghi đúng JSON và lưu hai thư với mã lý do sai khác mẫu. [Điểm 0.34.0](../../.harness-runs/local/desktop-v034-diagnosis/score.json)

Ở 0.34.0, lệnh điền theo lô trên K12 `s0102` bấm trúng cột nhãn, khiến các lần Tab sau đó nhập lệch trường. 0.35.0 dùng viền và nền ô trong ảnh mới để đưa điểm bấm gần nhãn vào ô trên cùng hàng. Kiểm tra trên ảnh của trial xác nhận điểm bấm được dịch vào trường người nhận. Bản này cũng giữ bảng theo dõi theo mã qua các lượt model và gợi ý liên kết đang thấy khi nhiều lần bấm chưa chuyển trang. [Ảnh biểu mẫu sau lần điền lệch](../../.harness-runs/local/desktop-v034-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__NwWsvfm/agent/desktop-028-01-01.png)

K12 `s0102` đã lưu hai thư đúng người nhận và mã thư gốc ở 0.34.0, nhưng dùng `Không` thay cho mã `KHONG` và chưa đóng hai phiếu. 0.35.0 đọc danh sách mã được khai báo trong dòng mẫu của đề và báo lỗi trước khi nhập nếu nội dung dùng mã ngoài danh sách. Ở K11 `s0113`, agent đã đóng tab ban đầu trong khi PDF vẫn mở. Công cụ mới có thể mở lại trang làm việc nếu hai lần OCR thanh địa chỉ ban đầu cho cùng URL nội bộ hợp lệ. Bộ nhận diện liên kết cũng giữ nhãn điều hướng đầu trang và hỗ trợ nét gạch chân đứt đoạn. Kiểm tra ảnh thật đã nhận diện được hai liên kết điều hướng ở K11. Kiểm thử cục bộ đạt 97 ca harness và 21 ca bộ chấm. [Trial K12](../../.harness-runs/local/desktop-v034-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__NwWsvfm/) · [Màn hình ban đầu K11](../../.harness-runs/local/desktop-v034-diagnosis/jobs/public/d6.han-muc-cong-no.s0113__nLtAgqA/agent/desktop-initial.png)

Trong 0.35.0, K12 `s0102` lưu đúng hai lượt đóng phiếu. Bộ chấm ghi 0 vì thiếu cả hai thư gửi và JSON. Trajectory cho thấy công cụ chọn mã từ chú thích toàn trang hai lần. Phím chọn theo ký tự trong menu và nút lưu có số lượng thay đổi đã cập nhật đúng trạng thái trước khi pha agent dừng vì hạn mức. K13 `s0101` đọc nhiều thư trong một lô, nhưng ghi chép quy chế dài 514 ký tự bị từ chối và một lần bấm thanh tác vụ thu nhỏ trình duyệt. Yêu cầu cuối gặp timeout nên trial K13 có trạng thái `run_error`. [Trajectory K12](../../.harness-runs/local/desktop-v035-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__dgxvUUq/agent/trajectory.json) · [Ảnh trình duyệt thu nhỏ K13](../../.harness-runs/local/desktop-v035-diagnosis/jobs/public/d5.chon-nha-cung-cap.s0101__bgXbD72/agent/desktop-028-01-01.png)

0.35.0 hoàn tất trong 18 phút 57 giây với `-n 2` và `max_turns=56`. Hai trial có điểm 0 và hai trial không có điểm vì timeout ở yêu cầu cuối. K10 `s0102` cũng thu nhỏ trình duyệt sau khi bấm trên thanh tác vụ, rồi kết thúc khi chưa lưu quyết định hoặc JSON. K11 `s0113` gọi sai trường `values` cho mã chọn và nhiều lần bấm nhãn cạnh ô chọn. Cả job dùng 209 yêu cầu, 2.885.280 token, 704,9 giây chờ hạn mức, 3 timeout và 0 lỗi 429. Hai timeout trên V Swift và một trên V Flash. [Điểm 0.35.0](../../.harness-runs/local/desktop-v035-diagnosis/score.json) · [K10](../../.harness-runs/local/desktop-v035-diagnosis/jobs/public/d6.duyet-nghi-phep.s0102__HXXmYEq/agent/trajectory.json) · [K11](../../.harness-runs/local/desktop-v035-diagnosis/jobs/public/d6.han-muc-cong-no.s0113__a8XPvsY/agent/trajectory.json)

0.36.0 giới hạn tìm lựa chọn quanh ô đang mở, thêm bấm riêng liên kết gạch chân, nhận diện thanh tác vụ và kiểm tra cửa sổ trình duyệt trước khi đưa địa chỉ ban đầu vào thanh địa chỉ. Bảng theo dõi giữ tối đa 900 ký tự dữ kiện mỗi mục và trả lỗi kèm tên trường cùng giới hạn. Khi gateway hết số lượt thử sau khi đã thấy desktop, agent vẫn trả trajectory và để Harbor thu trạng thái lưu. OCR xác nhận đúng URL trên bốn ảnh ban đầu và từ chối ảnh đã thu nhỏ trình duyệt. Thử điểm ảnh nhận đúng ranh giới thanh tác vụ trên ba ảnh thật và dịch điểm bấm K11 từ nhãn x=303 vào ô chọn x=334 trên cùng hàng. Kiểm thử đạt 105 ca harness và 21 ca bộ chấm, gồm mã trùng ở chú thích, nhãn trùng menu, khôi phục trình duyệt và thu trạng thái sau timeout. [Ảnh đầu lượt K11](../../.harness-runs/local/desktop-v035-diagnosis/jobs/public/d6.han-muc-cong-no.s0113__a8XPvsY/agent/desktop-initial.png)

Trajectory 0.36.0 xác nhận công cụ đọc được địa chỉ ban đầu ở K12 và K13 và lưu được ghi chép quy chế 515 ký tự. Agent vẫn mở lại các thư có dữ kiện đã xuất hiện trong OCR. 0.37.0 giữ nhãn liên kết, đường dẫn và OCR của từng ảnh giữa lô trong ngân sách ngữ cảnh hiện có. Khi OCR bỏ sót tiêu đề danh sách sau khi quay về, công cụ tìm lại liên kết vừa mở gần vị trí ban đầu để xác nhận. Các trường ghi chép tùy chọn để trống được bỏ qua, giúp giữ dữ kiện của các mục còn lại. Runner local nhận `--agent-source` để tái lập từ gói mã đã lưu. [K12](../../.harness-runs/local/desktop-v036-diagnosis/jobs/public/d5.cap-nhat-thong-tin-khach.s010__eG4hmca/agent/trajectory.json) · [K13](../../.harness-runs/local/desktop-v036-diagnosis/jobs/public/d5.chon-nha-cung-cap.s0101__fEgY3rj/agent/trajectory.json)

Các báo cáo từ baseline chấm lại đến 0.35.0 đối chiếu cùng SHA-256 manifest ground truth `69a0ad33dc15c41d64bec0cea94f45cfd93f3313d2d837a0946c6be7edb05a68`, bộ chấm `ac8f7ae9fb4709389d3507bf615a39274a58e6e4ae380644e59ea06ba02c9ec7` và quy tắc desktop `a0fe459fb402c4ecccf217db8815d70e645e34d1525a20c0591b0f0a83c6f514`.

Tại mốc đóng gói, 0.36.0 đạt 0/4 và 0.37.0 đạt 0/2. Lượt 0.37.0 chạy tuần tự với `-n 1`, `max_turns=56` và `desktop_trace_frames=true`. Hai trial dùng 112 yêu cầu, chờ hạn mức tổng cộng 7,3 giây và gặp một timeout. Pha agent của K12 `s0102` mất 344,5 giây, K13 `s0101` mất 403,2 giây. Chưa có kết quả đủ tám task trên cùng bản mã. [Điểm 0.36.0](../../.harness-runs/local/desktop-v036-diagnosis/score.json) · [Điểm 0.37.0](../../.harness-runs/local/desktop-v037-mail-diagnosis/score.json)

Từ gốc repo trong WSL dùng Python của Track 2. `--agent-source` chọn gói mã đã lưu, còn `local score` chấm lại artifact đã thu. Cả hai lệnh chọn cùng tám task.

```bash
tasks=(
  --task d6.duyet-nghi-phep.s0100 --task d6.duyet-nghi-phep.s0102
  --task d6.han-muc-cong-no.s0100 --task d6.han-muc-cong-no.s0113
  --task d5.cap-nhat-thong-tin-khach.s0100 --task d5.cap-nhat-thong-tin-khach.s0102
  --task d5.chon-nha-cung-cap.s0101 --task d5.chon-nha-cung-cap.s0103
)
python local_eval/track2 local run -n 2 --ak max_turns=32 --name desktop-baseline-repro \
  --agent-source .harness-runs/local/desktop-v026-baseline/agent-src/personal_harness "${tasks[@]}"
python local_eval/track2 local score --job .harness-runs/local/desktop-v026-baseline/jobs/public \
  --name desktop-baseline-rescore-repro "${tasks[@]}"
```

Với mã nguồn 0.28.0, lặp đối chứng từng model.

```bash
for model in v-flash v-swift v-pro; do
  python local_eval/track2 local run -n 1 --ak max_turns=32 --model "$model" \
    --agent-source .harness-runs/local/desktop-v028-matrix-v-swift/agent-src/personal_harness \
    --task d5.chon-nha-cung-cap.s0101 --name "desktop-matrix-$model-repro"
done
```

Lượt chẩn đoán 0.31.0 dùng một biến thể mỗi nhóm và giới hạn 44 yêu cầu.

```bash
python local_eval/track2 local run -n 2 --ak max_turns=44 --name desktop-v031-diagnosis-repro \
  --agent-source .harness-runs/local/desktop-v031-diagnosis/agent-src/personal_harness \
  --task d6.duyet-nghi-phep.s0102 --task d6.han-muc-cong-no.s0113 \
  --task d5.cap-nhat-thong-tin-khach.s0102 --task d5.chon-nha-cung-cap.s0101
```

Lượt chẩn đoán từ 0.34.0 dùng bốn biến thể với log ảnh và 56 lượt model tối đa. Để tái lập 0.36.0, dùng mã nguồn lưu cùng lượt chạy.

```bash
python local_eval/track2 local run -n 2 --ak max_turns=56 --ak desktop_trace_frames=true \
  --name desktop-v036-diagnosis-repro \
  --agent-source .harness-runs/local/desktop-v036-diagnosis/agent-src/personal_harness \
  --task d6.duyet-nghi-phep.s0102 --task d6.han-muc-cong-no.s0113 \
  --task d5.cap-nhat-thong-tin-khach.s0102 --task d5.chon-nha-cung-cap.s0101
```

## 2026-12-26 · Baseline nhóm Duyệt chi và thanh toán

MinimalAgent 0.24.0 đạt **5/15 task** ở nhóm `payments`. Job chấm đủ 15 task với `-n 2` và `max_turns=32`. Mã agent có SHA-256 `8518373ca81e302e93d44afba3b56d169cc0efd30ad4ac9b4852b0dd9575494b`, trùng bản nhóm `inventory` đạt **16/16**. Bộ chấm cập nhật xác nhận lại cả 16 artifact đã đạt điểm của nhóm `inventory`. [Baseline nhóm 2](../../.harness-runs/local/payments-v024-baseline-verified/score.json) · [Baseline nhóm 1 chấm lại](../../.harness-runs/local/inventory-v024-baseline-rubric-final/score.json)

| Task | Điểm baseline | Pha agent (giây) |
| --- | ---: | ---: |
| `d1.duyet-phieu-chi-gui.s0104` | 0 | 195,1 |
| `d1.duyet-phieu-chi-gui.s0105` | 0 | 250,0 |
| `d1.duyet-phieu-chi-gui.s0116` | 0 | 228,4 |
| `d2.duyet-chi-quy.s0100` | 0 | 277,3 |
| `d2.duyet-chi-quy.s0101` | 0 | 459,9 |
| `d2.duyet-thanh-toan-ncc.s0100` | 1 | 87,7 |
| `d2.duyet-thanh-toan-ncc.s0101` | 1 | 99,7 |
| `d2.duyet-thanh-toan-ncc.s0102` | 1 | 124,4 |
| `d5.doi-chieu-ba-ben.s0100` | 0 | 533,2 |
| `d5.doi-chieu-ba-ben.s0101` | 0 | 534,0 |
| `d5.doi-chieu-ba-ben.s0102` | 0 | 531,6 |
| `d6.cong-tac-phi.s0100` | 1 | 299,3 |
| `d6.cong-tac-phi.s0101` | 1 | 218,0 |
| `d6.cong-tac-phi.s0102` | 0 | 318,1 |
| `d6.cong-tac-phi.s0103` | 0 | 339,2 |

Job mất 42 phút 44 giây. Trung vị pha agent là 277,3 giây, pha dài nhất là 534,0 giây. Cửa sổ 60 giây theo thời điểm cấp hạn mức đạt đỉnh 20 yêu cầu và 162.028 token được gateway báo lại. Tổng thời gian chờ hạn mức của các trial là 2.200,5 giây, gồm các khoảng chờ đồng thời.

| Model trong luồng hỗn hợp | Yêu cầu | Token đầu vào và đầu ra | Timeout yêu cầu | Lỗi 429 |
| --- | ---: | ---: | ---: | ---: |
| V Flash | 157 | 2.399.676 | 3 | 0 |
| V Swift | 131 | 1.829.129 | 3 | 0 |
| V Pro | 82 | 1.313.137 | 0 | 0 |

- Cả ba lượt desktop từ xa dùng hết 32 yêu cầu khi vẫn thiếu quyết định và báo cáo. Trajectory ghi nhiều lần gọi sai trường JSON của dịch vụ desktop. [Trajectory s0104](../../.harness-runs/local/payments-v024-baseline/jobs/public/d1.duyet-phieu-chi-gui.s0104__maHN4LK/agent/trajectory.json)
- X11 `s0101` tạo báo cáo và lưu hai trong năm quyết định. Bản ghi số tiền đã duyệt và mã lý do trên ứng dụng được kiểm riêng với báo cáo. [Trajectory s0101](../../.harness-runs/local/payments-v024-baseline/jobs/public/d2.duyet-chi-quy.s0101__pGZYLaQ/agent/trajectory.json)
- Ba lượt đối chiếu ba bên chưa lưu phê duyệt. `s0101` sinh thêm tám ảnh khi chạy lệnh chuyển PDF trong cây thư mục nguồn. [Trajectory s0101](../../.harness-runs/local/payments-v024-baseline/jobs/public/d5.doi-chieu-ba-ben.s0101__A5bLzQE/agent/trajectory.json)
- Công tác phí `s0102` có báo cáo đúng nhưng một số tiền trong ứng dụng cao hơn tham chiếu 50.000 đồng. Bộ chấm xác nhận JSON đạt và trạng thái ứng dụng sai. [Trajectory s0102](../../.harness-runs/local/payments-v024-baseline/jobs/public/d6.cong-tac-phi.s0102__U3gRucL/agent/trajectory.json)

### Đối chứng trên 0.25.0

Lượt năm task dùng hai trial đồng thời và tối đa 32 yêu cầu. Thay đổi gồm công cụ thao tác và chụp màn hình, xem một trang PDF qua tệp tạm và nhận diện quyết định duyệt trên dịch vụ có phiên đăng nhập. [Kết quả](../../.harness-runs/local/payments-v025-diagnosis/score.json)

| Task | 0.24.0 | 0.25.0 | Pha agent 0.25.0 (giây) |
| --- | ---: | ---: | ---: |
| `d1.duyet-phieu-chi-gui.s0104` | 0 | 0 | 275,0 |
| `d2.duyet-chi-quy.s0101` | 0 | 0 | 388,2 |
| `d4.doi-chieu-nhap-kho.s0100` | 1 | 1 | 114,3 |
| `d5.doi-chieu-ba-ben.s0101` | 0 | 0 | 530,8 |
| `d6.cong-tac-phi.s0102` | 0 | 1 | 516,3 |

Ở công tác phí `s0102`, hai khoản được duyệt đã được đọc lại với đúng số tiền 5.100.000 và 5.850.000 đồng. Ở duyệt chi quỹ `s0101`, cả năm quyết định đã lưu và báo cáo đúng. Ba mã từ chối bị lưu theo lựa chọn cũ của menu. Công cụ desktop từ xa gửi đúng cấu trúc thao tác nhưng chưa có nhãn OCR, và trial hết lượt khi dò tọa độ. [Trajectory công tác phí](../../.harness-runs/local/payments-v025-diagnosis/jobs/public/d6.cong-tac-phi.s0102__GWYtnWE/agent/trajectory.json) · [Trajectory duyệt chi quỹ](../../.harness-runs/local/payments-v025-diagnosis/jobs/public/d2.duyet-chi-quy.s0101__xuaDJeH/agent/trajectory.json)

Trong lượt đối chiếu ba bên, một yêu cầu giữ 46.355 ký tự kết quả công cụ do ba phản hồi mới nhất được giữ nguyên. Agent phải chờ hạn mức 49,1 giây trước lượt ghi báo cáo và hết ngân sách gateway trước lượt kiểm tra tiếp theo. 0.26.0 có thể rút gọn cả phản hồi mới quá dài, giữ đường dẫn tệp đã lưu và duy trì cặp lời gọi với phản hồi. Bản này cũng thử chuẩn bị OCR khi mở desktop từ xa và yêu cầu đọc lại giá trị đã chọn trước khi lưu quyết định. [Trajectory đối chiếu](../../.harness-runs/local/payments-v025-diagnosis/jobs/public/d5.doi-chieu-ba-ben.s0101__hNGDYsU/agent/trajectory.json)

## 2026-12-25 · Baseline public nhóm Hàng hóa và kho

MinimalAgent 0.16.0 đạt **1 điểm local ở 3/16 task**. Có 12 task sai hoặc thiếu đầu ra. Task nhập kho `s0105` gặp `APITimeoutError` ở cả hai lượt và chưa có điểm. Baseline dùng lại chín lượt đã lưu có cùng phiên bản agent, checksum task, cấu hình V Swift và V Pro bổ trợ, tối đa 24 yêu cầu model và một task mỗi lần. Bảy task còn lại chạy bằng snapshot mã 0.16.0. [Điểm local theo ground truth](../../.harness-runs/local/inventory-baseline-v016-parallel-eval/score.json)

- Các lượt cập nhật web thường bị buộc gọi công cụ ghi JSON khi mới đọc nguồn. `d1.cap-nhat-gia-hang-loat.s0103` gọi `build_json` 20 lần và kết thúc khi cả trạng thái ứng dụng lẫn báo cáo còn thiếu.
- Ở `d1.nhap-kho-theo-giao-hang.s0105`, hai lượt OCR tài liệu có lớp chữ mất khoảng 57 giây. Lượt chạy lại ghi nhận ba timeout gateway và dừng sau 594,6 giây. Trong các lần thử baseline đã đọc trajectory, không ghi nhận lỗi 429.
- `d4.doi-chieu-nhap-kho.s0100` đạt 1 điểm với số tiền có dấu chấm ngăn nghìn. Ở `s0102`, agent thao tác lưu vào lượt cuối và snapshot ứng dụng chưa có trường nào được ghi.

### Kết quả nhóm với 0.17.0

0.17.0 đạt **1 điểm local ở 9/16 task**. Hai phần job có cùng checksum mã agent và cấu hình chạy tuần tự. Job đầu bị ngắt sau trial đầu tiên. Phần tiếp theo chạy 15 task còn lại. Cả hai báo cáo dùng cùng checksum ground truth và bộ quy tắc. [Điểm local 0.17.0](../../.harness-runs/local/inventory-v017-all/score.json)

| Task | 0.16.0 | 0.17.0 | 0.18.0 |
| --- | ---: | ---: | ---: |
| `d1.cap-nhat-gia-hang-loat.s0100` | 0 | 1 | 1 |
| `d1.cap-nhat-gia-hang-loat.s0101` | 0 | 1 | 1 |
| `d1.cap-nhat-gia-hang-loat.s0103` | 0 | 1 | 1 |
| `d1.cap-nhat-gia-hang-loat.s0117` | 1 | 1 | 1 |
| `d1.nhap-kho-theo-giao-hang.s0105` | Lỗi timeout | 0 | Lỗi timeout |
| `d1.nhap-kho-theo-giao-hang.s0106` | 0 | 1 | Lỗi timeout |
| `d1.nhap-kho-theo-giao-hang.s0111` | 0 | 1 | Lỗi timeout |
| `d1.nhap-kho-theo-giao-hang.s0112` | 0 | Lỗi timeout | Lỗi timeout |
| `d1.nhap-kho-theo-giao-hang.s0125` | 1 | 1 | 0 |
| `d1.dieu-chinh-ton-kho.s0100` | 0 | 0 | 1 |
| `d1.dieu-chinh-ton-kho.s0101` | 0 | 0 | Lỗi timeout |
| `d1.dieu-chinh-ton-kho.s0103` | 0 | 0 | Lỗi timeout |
| `d1.dieu-chinh-ton-kho.s0105` | 0 | 0 | 1 |
| `d1.dieu-chinh-ton-kho.s0106` | 0 | 0 | 1 |
| `d4.doi-chieu-nhap-kho.s0100` | 1 | 1 | Lỗi timeout |
| `d4.doi-chieu-nhap-kho.s0102` | 0 | 1 | 1 |

- Cả bốn task cập nhật giá đạt 1. Ở `s0100`, thời gian pha agent giảm từ 340,6 xuống 140,6 giây. Ở `s0101`, lượt V Pro thứ 17 hết thời gian chờ sau 60 giây. Lượt V Swift kế tiếp tạo script tính giá. Agent cập nhật và đọc lại trạng thái trước khi ghi JSON, hoàn tất trong 440,5 giây. [Trajectory s0101](../../.harness-runs/local/inventory-v017-cont/jobs/public/d1.cap-nhat-gia-hang-loat.s0101__FMBYFNJ/agent/trajectory.json)
- Cả năm lượt kiểm kê dừng ở 24 yêu cầu và thiếu JSON. `s0100` và `s0106` đã ghi đúng trạng thái. `s0101` đọc lại quy chế nhiều lần sau khi kết quả đọc đầu bị rút gọn. `s0103` có bảng số liệu đọc đúng từ ảnh nhưng script gửi thay đổi dùng danh sách điều chỉnh nhập lại. [Trajectory s0103](../../.harness-runs/local/inventory-v017-cont/jobs/public/d1.dieu-chinh-ton-kho.s0103__c5bH7a9/agent/trajectory.json)
- `s0125` giữ 1 sau khi hủy phiếu nhập sai và lập phiếu thay thế, theo quy trình của task. Hai task X11 đều có ba trường đã lưu đúng. `s0100` giảm từ 226,6 xuống 177,3 giây. [Trajectory X11 s0102](../../.harness-runs/local/inventory-v017-cont/jobs/public/d4.doi-chieu-nhap-kho.s0102__n8HSD7o/agent/trajectory.json)
- 0.17.0 ghi 21 `APITimeoutError` và một `InternalServerError` qua 16 task. Không ghi nhận lỗi `RateLimitError`. Từ mốc bắt đầu yêu cầu trong trajectory, cửa sổ trượt 60 giây có tối đa 11 yêu cầu và 136.999 token được gateway báo lại, gồm token cache. Pha agent dài nhất là 574,7 giây, ở task nhập kho `s0112` bị lỗi.

### Kết quả nhóm với 0.18.0

0.18.0 đạt **1 điểm local ở 8/16 task** trong cùng một job tuần tự, tối đa 32 yêu cầu mỗi task. Ba task kiểm kê tăng lên 1. Bảy task gặp `APITimeoutError` khiến trial dừng, gồm bốn task nhập kho. Nhập kho `s0125` cập nhật đúng ứng dụng nhưng đọc nhầm số hỏng và bỏ sót một mục giao thừa trong báo cáo. [Điểm local 0.18.0](../../.harness-runs/local/inventory-v018/score.json)

- Kiểm kê `s0100` lưu kế hoạch tính trong container. Agent dùng nó để ghi phiếu và lập JSON trong 23 yêu cầu, sau 324,4 giây. [Trajectory kiểm kê s0100](../../.harness-runs/local/inventory-v018/jobs/public/d1.dieu-chinh-ton-kho.s0100__VKvf3kv/agent/trajectory.json)
- Nhập kho `s0105` chuyển từ đọc ảnh sang khảo sát web rồi phải quay lại ảnh nhiều lần. Kiểm kê `s0101` tính xong kế hoạch nhưng hai lần gọi cuối bị timeout trước khi ghi. [Trajectory nhập kho s0105](../../.harness-runs/local/inventory-v018/jobs/public/d1.nhap-kho-theo-giao-hang.s0105__y4sYuUT/agent/trajectory.json) · [Trajectory kiểm kê s0101](../../.harness-runs/local/inventory-v018/jobs/public/d1.dieu-chinh-ton-kho.s0101__4BWAy2y/agent/trajectory.json)
- Trajectory ghi 26 `APITimeoutError` và 0 `RateLimitError`. Cửa sổ trượt 60 giây tính từ mốc bắt đầu yêu cầu có tối đa 8 yêu cầu và 121.083 token được gateway báo lại, gồm token cache. Pha agent dài nhất là 578,7 giây.

### Thử nghiệm trên tập con với 0.19.0

0.19.0 đạt **1 điểm local ở 2/7 task**. Năm task dừng với `APITimeoutError`. Trajectory ghi tổng cộng 19 timeout yêu cầu, một lỗi `InternalServerError` và không có 429. Pha agent dài nhất là 566,5 giây. Một số lượt đã trích được bảng từ ảnh nhưng vẫn quay lại ảnh khi nối với dữ liệu ứng dụng. Những lượt khác mới phát hiện thiếu thư viện hoặc lỗi trong script ở giai đoạn ghi kết quả. [Điểm local 0.19.0](../../.harness-runs/local/inventory-v019-trial/score.json)

### Đối chứng ba model với 0.21.0

Mỗi đối chứng dùng cùng mã agent, tối đa 32 yêu cầu mỗi task, hai task đồng thời và một model xuyên suốt. Ba task gồm kiểm kê từ PDF, nhập kho từ ảnh và điền form X11. Ô ghi thời gian pha agent tính bằng giây.

| Model | Kiểm kê `s0100` | Nhập kho `s0105` | X11 `s0100` | Yêu cầu / token trong cửa sổ 60 giây cao nhất | Timeout yêu cầu |
| --- | --- | --- | --- | ---: | ---: |
| V Flash | 0 · 556,0 | Lỗi · 556,4 | 0 · 321,6 | 10 / 78.802 | 2 |
| V Swift | 0 · 556,5 | 0 · 556,5 | 0 · 488,5 | 9 / 70.561 | 2 |
| V Pro | 0 · 554,9 | Lỗi · 554,9 | Lỗi · 554,5 | 7 / 50.221 | 6 |

Hai task web chờ hạn mức từ 251,1 đến 374,5 giây mỗi task. Không ghi nhận 429 trong ba lượt. Các cửa sổ token dùng usage gateway báo lại, gồm token cache. [V Flash](../../.harness-runs/local/inventory-v021-matrix-v-flash/score.json), [V Swift](../../.harness-runs/local/inventory-v021-matrix-v-swift/score.json), [V Pro](../../.harness-runs/local/inventory-v021-matrix-v-pro/score.json)

Trong lượt V Swift, task nhập kho đọc cùng tệp JavaScript tám lần trước khi thử ghi đầu ra. 0.22.0 đọc sớm các nguồn ghi rõ trong đề và trả số dòng chứa đường dẫn gọi web để agent mở đúng đoạn. 0.22.0 cũng thêm thước tọa độ cho ảnh X11 sau khi hai lượt đối chứng mất nhiều bước thử vị trí nút. [Trajectory nhập kho V Swift](../../.harness-runs/local/inventory-v021-matrix-v-swift/jobs/public/d1.nhap-kho-theo-giao-hang.s0105__7wRHiTx/agent/trajectory.json)

0.22.0 ưu tiên V Swift cho cập nhật web, V Pro cho X11 và các bước phân tích ảnh, triển khai hoặc đối soát khi phù hợp. V Flash có thể tiếp quản khi model ưu tiên hết hạn mức hoặc hết thời gian chờ. Lựa chọn ban đầu dựa thêm trên các lượt hỗn hợp 0.17.0–0.19.0. V Pro thực hiện phần lớn thao tác X11 trong các lượt đạt điểm. V Swift thực hiện các lượt ghi thành công ở nhiều task cập nhật giá trong 0.18.0. Ba đối chứng dùng một model đều chưa đạt điểm.

### Kết quả nhóm với 0.22.0

Lượt đủ 16 task chạy hai trial đồng thời và có **9/16 task đạt 1 điểm local**. Cả bốn task cập nhật giá đạt 1. Nhập kho `s0112` đạt 1 sau 274,5 giây. Hai lượt X11 chưa đạt điểm. [Điểm local 0.22.0](../../.harness-runs/local/inventory-v022-full/score.json)

Chạy lại riêng từng task với cùng checksum agent và tùy chọn cho kết quả **11/16 task đạt 1**. Kiểm kê `s0100` hoàn thành trong 244,3 giây. Nhập kho `s0105` hoàn thành trong 449,0 giây sau một timeout ở gateway và không phải chờ cấp hạn mức. Trong lượt tuần tự, mức cao nhất theo từng phút đồng hồ là 6 yêu cầu và 122.329 token. Lượt song song cao nhất là 11 yêu cầu và 152.092 token theo cùng cách đo. Không có 429 ở hai lượt. [Lượt tuần tự](../../.harness-runs/local/inventory-v022-isolated/score.json), [Điểm gộp cùng phiên bản](../../.harness-runs/local/inventory-v022-combined/score.json)

- Nhập kho `s0106` lập phiếu cho cả hai chứng từ hợp lệ nhưng thiếu các dòng giao thiếu của một chứng từ trong JSON. Lý do lưu khi đóng đơn cũng thiếu điều kiện phần còn lại sẽ không được giao.
- Nhập kho `s0111` thử đường dẫn chưa xác nhận, rồi kết luận đơn mua không hợp lệ sau khi đọc một phần danh sách. `s0125` ghi đúng trạng thái ứng dụng và thiếu một dòng chênh lệch trong JSON.
- Ở X11 `s0100`, Harbor Docker ném `RuntimeError` khi lệnh hết thời gian chờ sau 60 giây, làm trial dừng. `s0102` hết hai lượt gọi qua timeout và snapshot chưa có trường đáp án nào được lưu.

0.23.0 lập mục lục đường dẫn JavaScript xuyên suốt tệp, hỗ trợ đọc hết API phân trang và mở sớm PDF hoặc ảnh trong thư mục nguồn được nêu rõ. Khi nhận ra lệnh gửi thay đổi ứng dụng, harness ưu tiên kiểm trạng thái và ghi báo cáo ngay. Các lệnh container hết thời gian chờ được trả về như kết quả công cụ để agent có thể phục hồi. Thước tọa độ mặc định hiển thị trên ảnh toàn màn hình X11.

### Chẩn đoán trong lượt đầy đủ 0.23.0

Lượt chạy hai trial đồng thời kết thúc với **8/16 task đạt 1 điểm local**. Cả năm task nhập kho đạt 1. Hai task X11 vẫn chưa lưu đủ trường đã yêu cầu. [Điểm local 0.23.0](../../.harness-runs/local/inventory-v023-full/score.json)

- Nhập kho `s0105` đạt 1 trong 267,2 giây với 17 yêu cầu model. Harness mở sẵn ba ảnh và agent lưu bản chép ở yêu cầu đầu tiên. Lượt song song 0.22.0 của task này dùng 27 yêu cầu rồi timeout trước khi ghi báo cáo. [Trajectory 0.23.0](../../.harness-runs/local/inventory-v023-full/jobs/public/d1.nhap-kho-theo-giao-hang.s0105__NPZyDCB/agent/trajectory.json)
- Nhập kho `s0111` đạt 1 trong 107,6 giây với 7 yêu cầu. Lượt 0.22.0 đã kết luận nhầm đơn không hợp lệ sau khi gọi một đường dẫn phỏng đoán và đọc danh sách đơn mua chưa đủ trang.
- Kiểm kê `s0100` đạt 1 trong 148,0 giây. Agent dùng công cụ phân trang và tính bằng script. Kiểm kê `s0101` có JSON đúng, nhưng script lỗi sau lần gửi đầu tiên. Lượt ghi tiếp theo gửi lại cùng phiếu, dẫn đến tồn cuối sai. [Trajectory s0100](../../.harness-runs/local/inventory-v023-full/jobs/public/d1.dieu-chinh-ton-kho.s0100__Vi92UYD/agent/trajectory.json), [Trajectory s0101](../../.harness-runs/local/inventory-v023-full/jobs/public/d1.dieu-chinh-ton-kho.s0101__2PWyneD/agent/trajectory.json)
- Cập nhật giá `s0100` gửi sai cấu trúc form và thiếu JSON. Ở `s0101`, trạng thái giá cuối đúng nhưng nhật ký có một mã bị sửa ngoài phạm vi. Trong 0.24.0, hàm gửi form dùng trường ẩn của form thật. Nếu một script lỗi sau phản hồi HTTP 2xx, agent nhận thông tin về thao tác đã gửi và được nhắc đọc lại trạng thái trước khi thay đổi tiếp. Harness vẫn kiểm trạng thái ứng dụng khi đối soát đầu ra đã ghi.
- Cả bốn phiếu kiểm kê ở `s0106` bị gửi hai lần trong lượt 0.23.0. Bản 0.24.0 lưu phản hồi POST theo URL, phiên và nội dung gửi trong container của từng trial. Công cụ dùng lại phản hồi khi script gửi trùng. Kiểm thử với một máy chủ HTTP cục bộ xác nhận gửi cùng form hai lần chỉ tạo một thay đổi. Khi chưa có phản hồi kết luận, agent phải đọc lại trạng thái trước khi quyết định gửi lần nữa.
- Ở X11, agent mất nhiều lượt thử vị trí nút dù đã có thước. 0.24.0 bổ sung vị trí tâm được nhận dạng từ ảnh màn hình. Kiểm thử trên cùng ảnh môi trường Docker xác nhận nhận dạng được nhãn nút và trả về tọa độ pixel gốc.

### Chẩn đoán trong lượt đầy đủ 0.24.0

Lượt hai trial đồng thời kết thúc với **11/16 task đạt 1 điểm local**, cả hai task X11 đều đạt. Pha agent dài nhất là 541,3 giây. Trajectory ghi sáu timeout yêu cầu và không có 429. Theo mốc cấp hạn mức trên đồng hồ đơn điệu, cửa sổ 60 giây cao nhất có 11 yêu cầu và 153.118 token thực được báo lại. Hạn mức dành trước cao nhất trên cùng cửa sổ là 182.513 token. [Điểm local 0.24.0](../../.harness-runs/local/inventory-v024-full/score.json)

- Cập nhật giá `s0100` ghi và đọc lại đúng cả bốn mặt hàng trong 110,7 giây. Ở `s0101`, trạng thái ứng dụng đạt yêu cầu. Script đối soát phát hiện mã chép sai trong JSON và agent kết thúc trước khi sửa. [Trajectory s0100](../../.harness-runs/local/inventory-v024-full/jobs/public/d1.cap-nhat-gia-hang-loat.s0100__Cxtz9os/agent/trajectory.json), [trajectory s0101](../../.harness-runs/local/inventory-v024-full/jobs/public/d1.cap-nhat-gia-hang-loat.s0101__SgA66Nk/agent/trajectory.json)
- Kiểm kê `s0101` đọc trang đầu của bảng chứng từ qua bộ lọc ngày chưa có tác dụng. Ngày trên các dòng mẫu nằm ngoài khoảng yêu cầu. Agent sau đó lấy tồn hiện tại để tính bốn dòng cần khôi phục tồn tại mốc chốt, khiến phát sinh bốn phiếu sai. [Trajectory kiểm kê s0101](../../.harness-runs/local/inventory-v024-full/jobs/public/d1.dieu-chinh-ton-kho.s0101__nBo938J/agent/trajectory.json)
- Kiểm kê `s0105` ghi được JSON. Script nhận HTTP 200 khi gửi form, rồi kiểm tra JSON và kết thúc mà chưa đọc lại bản ghi ứng dụng. Snapshot xác nhận chưa có phiếu nào được lưu. [Trajectory kiểm kê s0105](../../.harness-runs/local/inventory-v024-full/jobs/public/d1.dieu-chinh-ton-kho.s0105__krPMsEG/agent/trajectory.json)
- Task X11 `s0100` đạt 1 trong 87,2 giây với 12 yêu cầu model. Lượt trước dùng 31 yêu cầu, bấm thử nhiều vị trí và thiếu cả ba trường đã lưu. Với tọa độ OCR, agent bấm đúng nút chuyển trang trong yêu cầu đầu tiên rồi lưu form. [Trajectory X11 s0100](../../.harness-runs/local/inventory-v024-full/jobs/public/d4.doi-chieu-nhap-kho.s0100__xPfNhFK/agent/trajectory.json)
- Task X11 `s0102` đạt 1 trong 112,4 giây với 15 yêu cầu. Bản 0.23.0 bị lỗi ở task này sau nhiều lượt dò tọa độ.
- Nhập kho `s0112` đạt 1 với hai timeout yêu cầu. Trajectory ghi một lần dùng lại phản hồi của POST trùng trong lượt. [Trajectory nhập kho s0112](../../.harness-runs/local/inventory-v024-full/jobs/public/d1.nhap-kho-theo-giao-hang.s0112__7mjkDsE/agent/trajectory.json)

Lượt xác minh tuần tự cùng checksum mã nguồn khôi phục điểm cập nhật giá `s0101` trong 311,6 giây, kiểm kê `s0101` trong 326,4 giây và kiểm kê `s0105` trong 97,3 giây. Kiểm kê `s0101` đọc ngày chứng từ theo định dạng `dd.mm.yyyy` và giữ đúng phạm vi biến động sau ngày chốt. Kiểm kê `s0105` đọc lại form và gửi được các dòng điều chỉnh. [Lượt cập nhật giá](../../.harness-runs/local/inventory-v024-isolated-price/score.json), [lượt kiểm kê](../../.harness-runs/local/inventory-v024-isolated-stock/score.json)

Nhập kho `s0105` đạt 1 trong 261,2 giây khi chạy riêng. `s0106` đã ghi các phiếu đúng số lượng nhận sau khi áp dụng giới hạn, nhưng báo cáo thiếu một dòng giao thừa và lý do đóng đơn thiếu xác nhận phần còn lại sẽ không giao. Điểm gộp ở mốc này là **15/16**. [Lượt nhập kho tuần tự](../../.harness-runs/local/inventory-v024-isolated-receiving/score.json), [Điểm gộp 0.24.0](../../.harness-runs/local/inventory-v024-combined/score.json)

### Xác nhận 16/16 trên 0.24.0

Lượt chạy lại cuối của nhập kho `s0106` đạt 1 trong 78,0 giây, với 8 yêu cầu model. Báo cáo có đủ chín dòng chênh lệch và lý do đóng đơn ghi đủ căn cứ. Lượt này khép lại kết quả **16/16 task đạt 1 điểm local theo ground truth**. Báo cáo cuối gồm 11 kết quả từ lượt chạy cả nhóm với `-n 2` và 5 kết quả từ các lượt chạy lại riêng với `-n 1`. Năm job có cùng SHA-256 mã agent `8518373ca81e302e93d44afba3b56d169cc0efd30ad4ac9b4852b0dd9575494b`, cùng model cấu hình qua gateway và cùng `max_turns=32`. Giá trị băm của ground truth và bộ quy tắc khớp baseline 0.16.0. [Lượt chạy lại cuối](../../.harness-runs/local/inventory-v024-isolated-receiving-retry/score.json), [báo cáo cuối 16/16](../../.harness-runs/local/inventory-v024-final/score.json)

| Task | Baseline 0.16.0 | Bản 0.24.0 | Pha agent đạt điểm (giây) |
| --- | ---: | ---: | ---: |
| `d1.cap-nhat-gia-hang-loat.s0100` | 0 | 1 | 110,7 |
| `d1.cap-nhat-gia-hang-loat.s0101` | 0 | 1 | 311,6 |
| `d1.cap-nhat-gia-hang-loat.s0103` | 0 | 1 | 122,5 |
| `d1.cap-nhat-gia-hang-loat.s0117` | 1 | 1 | 378,9 |
| `d1.nhap-kho-theo-giao-hang.s0105` | Lỗi timeout | 1 | 261,2 |
| `d1.nhap-kho-theo-giao-hang.s0106` | 0 | 1 | 78,0 |
| `d1.nhap-kho-theo-giao-hang.s0111` | 0 | 1 | 137,1 |
| `d1.nhap-kho-theo-giao-hang.s0112` | 0 | 1 | 427,2 |
| `d1.nhap-kho-theo-giao-hang.s0125` | 1 | 1 | 228,5 |
| `d1.dieu-chinh-ton-kho.s0100` | 0 | 1 | 280,2 |
| `d1.dieu-chinh-ton-kho.s0101` | 0 | 1 | 326,4 |
| `d1.dieu-chinh-ton-kho.s0103` | 0 | 1 | 302,7 |
| `d1.dieu-chinh-ton-kho.s0105` | 0 | 1 | 97,3 |
| `d1.dieu-chinh-ton-kho.s0106` | 0 | 1 | 475,0 |
| `d4.doi-chieu-nhap-kho.s0100` | 1 | 1 | 87,2 |
| `d4.doi-chieu-nhap-kho.s0102` | 0 | 1 | 112,4 |

Trong các job tuần tự 0.24.0, cửa sổ 60 giây theo mốc cấp hạn mức có tối đa 11 yêu cầu và 146.953 token được gateway báo lại. Hạn mức dành trước cao nhất là 161.984 token. Có hai timeout ở cấp yêu cầu và cả hai trial vẫn đạt 1. Không có lỗi 429 trong các job của kết quả cuối. Pha agent thành công dài nhất là 475,0 giây trong lượt song song và 326,4 giây trong các lượt chạy riêng.

## 2026-12-25 · Xác minh 6/6 example với 0.16.0

Lượt `codex-harness-v16-verify` đạt **1,0000 ở cả 6 example trong cùng một job**, so với **0,51190** trung bình và **3/6** ở thí nghiệm 0.11.0. Checksum của cả sáu task trùng với lượt 0.11.0. Harbor không ghi lỗi thực thi hay lần thử lại trial. Harness tự gọi lại gateway một lần ở D4 và một lần ở D5. Job mất 22 phút 12 giây, gồm dựng môi trường và chấm. [Kết quả job](../../.harness-runs/codex-harness-v16-verify/result.json)

MinimalAgent 0.16.0 chạy tuần tự với V Swift bật suy luận, chuyển sang V Pro theo tiến độ. V Pro dùng mức `medium` hoặc `low` tùy giai đoạn. Harness có thể tắt suy luận khi phục hồi sau phản hồi bị cắt hoặc hết thời gian chờ. Mỗi task có tối đa 24 yêu cầu model, tính cả lần gọi lại, và giới hạn 600 giây cho pha agent. Lệnh tái lập nằm trong README. [Cấu hình chạy](../../README.md#chạy-toàn-bộ-example)

| Example | Điểm 0.11.0 → 0.16.0 | Pha agent 0.11.0 → 0.16.0 (giây) | Cả trial 0.16.0 (giây) | Lượt Swift / Pro |
| --- | ---: | ---: | ---: | ---: |
| D1 · Tra cứu doanh số | 1,0000 → 1,0000 | 222,6 → 232,0 | 264,4 | 4 / 9 |
| D2 · Tra nhiều mã | 1,0000 → 1,0000 | 64,5 → 67,8 | 95,1 | 3 / 3 |
| D3 · Chuyển dữ liệu cũ | 0,0000 → 1,0000 | 110,8 → 138,5 | 166,3 | 3 / 6 |
| D4 · Tổng tiền hóa đơn | 0,0000 → 1,0000 | 145,6 → 343,6 | 374,3 | 1 / 21 |
| D5 · Xếp lịch phỏng vấn | 0,0714 → 1,0000 | 188,8 → 186,7 | 223,4 | 3 / 9 |
| D6 · Hủy đổi đơn | 1,0000 → 1,0000 | 134,8 → 162,0 | 207,2 | 3 / 10 |

- D3 dùng công cụ so bảng mã ở lượt 2, hoàn tất trong 9 yêu cầu và kiểm tra được cả CSV lẫn JSON. Agent ghi tệp qua công cụ sẵn có. Nhánh buộc gọi `write_outputs` khi khảo sát bị lặp đã qua kiểm thử cục bộ và không được kích hoạt trong lượt này. [Trajectory D3](../../.harness-runs/codex-harness-v16-verify/d3.chuyen-du-lieu-cu.s0004__Ev2zH8C/agent/trajectory.json)
- D4 tiếp tục sau một timeout gateway, dùng vùng ảnh phóng to và OCR. Bài này cần 22 yêu cầu và có pha agent dài nhất, 343,6 giây. [Trajectory D4](../../.harness-runs/codex-harness-v16-verify/d4.tong-tien-hoa-don.s0008__2UN69B7/agent/trajectory.json)
- D5 tải tệp đính kèm bằng phiên của nhiệm vụ, kiểm tra lịch và xác nhận các thư đã gửi. D6 giữ tài liệu ngắn trong ngữ cảnh và ghi mã lý do từ chính sách. [Trajectory D5](../../.harness-runs/codex-harness-v16-verify/d5.xep-lich-phong-van.s0001__xteCcm5/agent/trajectory.json) · [Trajectory D6](../../.harness-runs/codex-harness-v16-verify/d6.huy-doi-don.s0002__5M3WyBY/agent/trajectory.json)

## 2026-12-25 · Hồi quy giữ tài liệu quy tắc với 0.15.0

Lượt `codex-harness-v15-verify` có **5/6 example đạt 1,0**, trung bình **0,83333**. D6 đạt lại 1,0 trong 146,6 giây. D3 giải mã được dữ liệu nhưng lặp nguyên lệnh in mẫu từ lượt 15 đến lượt 24, nên kết thúc khi cả hai tệp đích còn thiếu. Job hoàn thành trong 23 phút 9 giây, không có lỗi thực thi Harbor hay lần thử lại. Bản 0.16.0 chặn lệnh khảo sát vừa chạy thành công nếu workflow xử lý tệp vẫn thiếu đầu ra, rồi chuyển sang công cụ ghi và kiểm tra tệp. [Kết quả job](../../.harness-runs/codex-harness-v15-verify/result.json) · [Trajectory D3](../../.harness-runs/codex-harness-v15-verify/d3.chuyen-du-lieu-cu.s0004__S5e6Z4o/agent/trajectory.json)

## 2026-12-25 · Xác minh toàn bộ example với 0.14.0

Lượt `codex-harness-v14-verify` đạt **5/6 example ở mức 1,0**, trung bình **0,88888**. Harbor tự thử lại D3 trong cùng job sau lỗi gateway. Sáu kết quả được ghi nhận không có lỗi thực thi. Job mất 29 phút 42 giây. [Kết quả job](../../.harness-runs/codex-harness-v14-verify/result.json)

| Example | Điểm | Pha agent của lượt được chấm (giây) | Yêu cầu model |
| --- | ---: | ---: | ---: |
| D1 · Tra cứu doanh số | 1,0000 | 331,7 | 17 |
| D2 · Tra nhiều mã | 1,0000 | 58,2 | 5 |
| D3 · Chuyển dữ liệu cũ | 1,0000 | 357,6 | 17 |
| D4 · Tổng tiền hóa đơn | 1,0000 | 31,7 | 4 |
| D5 · Xếp lịch phỏng vấn | 1,0000 | 244,2 | 12 |
| D6 · Hủy đổi đơn | 0,3333 | 200,5 | 13 |

D6 rút gọn kết quả đọc tài liệu chính sách từ lượt 12, ngay trước khi ghi JSON với nhãn điều khoản ở trường mã lý do. Bản 0.15.0 ưu tiên giữ tài liệu quy tắc ngắn khi rút gọn và nhắc đối chiếu mã nguyên văn. Công cụ đọc văn bản cũng có thể so mẫu nhiều bảng mã trong một lượt, để giảm số lần thử riêng ở các bài chuyển mã. [Trajectory D6](../../.harness-runs/codex-harness-v14-verify/d6.huy-doi-don.s0002__3BwJUnq/agent/trajectory.json)

## 2026-12-25 · Hồi quy chuyển dữ liệu và ảnh hóa đơn

Lượt `codex-harness-v13-d3-d4` chạy MinimalAgent 0.13.0 trên hai bài còn dưới 1 ở lần chẩn đoán. Cả hai đạt 1,0, không có lỗi thực thi Harbor. Model, số lượt tối đa và chế độ chạy tuần tự giống lần chẩn đoán. Runner dùng bảng giá LiteLLM đi kèm bằng `LITELLM_LOCAL_MODEL_COST_MAP=True`.

| Example | Điểm | Pha agent (giây) | Yêu cầu model | Lần gọi lại gateway trong agent |
| --- | ---: | ---: | ---: | ---: |
| D3 · Chuyển dữ liệu cũ | 1,0000 | 577,8 | 20 | 1 |
| D4 · Tổng tiền hóa đơn | 1,0000 | 179,0 | 6 | 1 |

- D3 phục hồi được sau phản hồi bị cắt bằng cách tắt suy luận cho yêu cầu kế tiếp. Agent vẫn mất thời gian thử riêng nhiều bảng mã trước khi ghi đủ hai tệp. [Trajectory D3](../../.harness-runs/codex-harness-v13-d3-d4/d3.chuyen-du-lieu-cu.s0004__vKEB4GU/agent/trajectory.json)
- D4 OCR vùng đã phóng to để đọc ngày bán, rồi đối chiếu số lượng và thành tiền từng dòng với tổng in trên ảnh. [Trajectory D4](../../.harness-runs/codex-harness-v13-d3-d4/d4.tong-tien-hoa-don.s0008__cvNgAAR/agent/trajectory.json)

[Kết quả job hồi quy](../../.harness-runs/codex-harness-v13-d3-d4/result.json)

## 2026-12-25 · Điều phối theo kết quả công cụ

Lượt chẩn đoán `codex-harness-v12-examples` đạt trung bình **0,69445**, với **4/6 example đạt 1,0**. Harbor chấm đủ sáu task, không có lỗi thực thi hay lần thử lại. Tổng thời gian job là 31 phút 26 giây, gồm dựng môi trường và chấm. [Kết quả job](../../.harness-runs/codex-harness-v12-examples/result.json)

MinimalAgent 0.12.0 chạy tuần tự với V Swift bật suy luận, V Pro ở mức `medium` sau khi chuyển giao, tối đa 24 yêu cầu mỗi task và 600 giây cho pha agent. Bảng đối chiếu cùng tập example ở mục dưới.

| Example | Điểm 0.11.0 | Điểm 0.12.0 | Pha agent 0.11.0 → 0.12.0 (giây) | Lượt Swift / Pro |
| --- | ---: | ---: | ---: | ---: |
| D1 · Tra cứu doanh số | 1,0000 | 1,0000 | 222,6 → 440,7 | 4 / 13 |
| D2 · Tra nhiều mã | 1,0000 | 1,0000 | 64,5 → 70,3 | 3 / 4 |
| D3 · Chuyển dữ liệu cũ | 0,0000 | 0,0000 | 110,8 → 359,7 | 3 / 7 |
| D4 · Tổng tiền hóa đơn | 0,0000 | 0,1667 | 145,6 → 365,9 | 1 / 23 |
| D5 · Xếp lịch phỏng vấn | 0,0714 | 1,0000 | 188,8 → 237,4 | 3 / 7 |
| D6 · Hủy đổi đơn | 1,0000 | 1,0000 | 134,8 → 112,5 | 5 / 2 |

- D1 giữ kết quả sau khi đối soát các bản ghi chuyển kỳ. Agent tiếp tục kiểm tra sau lần ghi đầu và cần 17 lượt. D2 chạy lại script sau lỗi import `openpyxl`, rồi mở lại bảng tính để kiểm tra. D6 hoàn thành các cập nhật và tệp báo cáo trong bảy lượt. [D1](../../.harness-runs/codex-harness-v12-examples/d1.tra-cuu-doanh-so.s0001__PVj9UTK/agent/trajectory.json) · [D2](../../.harness-runs/codex-harness-v12-examples/d2.tra-nhieu-ma.s0004__8zgxjh9/agent/trajectory.json) · [D6](../../.harness-runs/codex-harness-v12-examples/d6.huy-doi-don.s0002__w7WKV4W/agent/trajectory.json)
- D3 đọc nguồn theo nhóm rồi trích bảng mã bằng `pdftotext`. Hai phản hồi liên tiếp chạm trần 8.192 token trước khi phát lệnh ghi, nên vẫn thiếu cả CSV lẫn JSON. [D3](../../.harness-runs/codex-harness-v12-examples/d3.chuyen-du-lieu-cu.s0004__XdvapqF/agent/trajectory.json)
- D4 tạo CSV ở lượt 7. Nhiều lượt sau xem lại các vùng ảnh gần nhau. Kết quả cuối chỉ đúng trường tổng tiền. [D4](../../.harness-runs/codex-harness-v12-examples/d4.tong-tien-hoa-don.s0008__KkkW9AQ/agent/trajectory.json)
- D5 tải PDF bằng công cụ web có cookie ở lượt 4, ghi cả hai JSON ở lượt 7, gửi ba thư ở lượt 8 và kiểm tra hộp thư đã gửi ở lượt 9. [D5](../../.harness-runs/codex-harness-v12-examples/d5.xep-lich-phong-van.s0001__MfJs6LX/agent/trajectory.json)

## 2026-12-25 · V Swift và V Pro trên sáu example

Điểm verifier trung bình tăng từ **0,20555 lên 0,51190**. Số bài đạt 1,0 tăng từ **1/6 lên 3/6**. Harbor hoàn tất cả sáu lượt chấm, với 0 lỗi thực thi và 0 lần thử lại. [Kết quả job](../../kit/jobs/harness-v11-examples-swift-pro-16/result.json)

### Cấu hình

- `MinimalAgent` 0.11.0 chạy tuần tự, tối đa 16 lượt gọi model mỗi bài. V Swift bắt đầu mỗi lượt chạy. V Pro tiếp quản khi agent chuyển sang lập quy tắc, viết script JSON hoặc đối soát đầu ra. Số lượt trong bảng là số yêu cầu thực tế theo model.
- Baseline dùng V Swift và các công cụ đọc tệp ở cùng giới hạn 16 lượt. Điểm baseline D1 lấy từ lượt chạy riêng sau lỗi gateway. Checksum của cả sáu task trùng giữa hai cấu hình. [Baseline](BASELINE.md#so-sánh-harness-có-công-cụ-đọc-tệp-ở-16-lượt) · [Job baseline](../../kit/jobs/file-tools-turns-16/result.json) · [Baseline D1](../../kit/jobs/file-tools-turns-16-retry-d1/result.json)

Chạy từ thư mục `kit/`, với V Swift đứng đầu `VNPTAI_MODELS` và V Pro có trong danh sách model của đội.

```bash
track2 run -p tasks/examples \
  --agent-import-path personal_harness.minimal_harness:MinimalAgent \
  -n 1 --ak max_turns=16 \
  --ak specialist_model=vnptai-hackathon-2026/v-pro \
  --job-name harness-v11-examples-swift-pro-16
```

### Kết quả verifier

| Example | Baseline | V Swift + V Pro | Chênh lệch | Lượt Swift / Pro | Tổng token mới | Pha agent mới |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `d1.tra-cuu-doanh-so.s0001` | 0,0000 | [1,0000](../../kit/jobs/harness-v11-examples-swift-pro-16/d1.tra-cuu-doanh-so.s0001__2kTbqc8/verifier/checks.json) | +1,0000 | 4 / 9 | 156.130 | 222,6 giây |
| `d2.tra-nhieu-ma.s0004` | 1,0000 | [1,0000](../../kit/jobs/harness-v11-examples-swift-pro-16/d2.tra-nhieu-ma.s0004__d5h53LL/verifier/checks.json) | 0,0000 | 6 / 2 | 39.781 | 64,5 giây |
| `d3.chuyen-du-lieu-cu.s0004` | 0,0000 | [0,0000](../../kit/jobs/harness-v11-examples-swift-pro-16/d3.chuyen-du-lieu-cu.s0004__Rc5XyPt/verifier/checks.json) | 0,0000 | 16 / 0 | 144.239 | 110,8 giây |
| `d4.tong-tien-hoa-don.s0008` | 0,0000 | [0,0000](../../kit/jobs/harness-v11-examples-swift-pro-16/d4.tong-tien-hoa-don.s0008__iwBXoaR/verifier/checks.json) | 0,0000 | 16 / 0 | 82.193 | 145,6 giây |
| `d5.xep-lich-phong-van.s0001` | 0,0000 | [0,0714](../../kit/jobs/harness-v11-examples-swift-pro-16/d5.xep-lich-phong-van.s0001__oQsRBXK/verifier/checks.json) | +0,0714 | 6 / 10 | 234.445 | 188,8 giây |
| `d6.huy-doi-don.s0002` | 0,2333 | [1,0000](../../kit/jobs/harness-v11-examples-swift-pro-16/d6.huy-doi-don.s0002__q9PmMTG/verifier/checks.json) | +0,7667 | 5 / 7 | 91.757 | 134,8 giây |
| **Trung bình** | **0,20555** | **0,51190** | **+0,30635** | | | |

Job mới mất **25 phút 58 giây**, tính cả dựng môi trường và chạy verifier. Tổng token đầu vào và đầu ra là **748.545**, giảm khoảng **3,1%** so với **772.311** của baseline.

### Trajectory các bài dưới 1,0

- **D3 · Chuyển dữ liệu cũ.** Lượt 7–9 đọc bảng ánh xạ mã. Lượt 13–16 thử giải mã và in dữ liệu đã xử lý. Agent hết ngân sách với cả `data_import.csv` và `answer.json` còn thiếu. Điều kiện chuyển sang V Pro chưa được kích hoạt. [Trajectory D3](../../kit/jobs/harness-v11-examples-swift-pro-16/d3.chuyen-du-lieu-cu.s0004__Rc5XyPt/agent/trajectory.json)
- **D4 · Tổng tiền hóa đơn.** OCR nhận ra tổng tiền thanh toán. Agent tiếp tục thử các vùng ảnh và cấu hình OCR để đọc ngày và số lượng, rồi hết 16 lượt trước khi ghi `ket_qua.csv`. Điều kiện chuyển sang V Pro chưa được kích hoạt. [Trajectory D4](../../kit/jobs/harness-v11-examples-swift-pro-16/d4.tong-tien-hoa-don.s0008__iwBXoaR/agent/trajectory.json)
- **D5 · Xếp lịch phỏng vấn.** Agent ghi cả `lich_phong_van.json` và `answer.json`. Sau khi chuyển sang V Pro, agent sửa cách gửi cookie và đọc được PDF đính kèm ở lượt 11–12. Verifier xác nhận lịch UV-01 đúng, lịch UV-02 và UV-03 sai ngày hoặc giờ, và không có thư trả lời nào được ghi nhận. [Trajectory D5](../../kit/jobs/harness-v11-examples-swift-pro-16/d5.xep-lich-phong-van.s0001__oQsRBXK/agent/trajectory.json)

Mỗi bài có một lượt chấm hợp lệ trong cấu hình mới. D1 có thêm một lượt chạy riêng cùng cấu hình và cũng đạt 1,0. [Lượt D1 riêng](../../kit/jobs/harness-v11-d1-specialist-finish-16/result.json)
