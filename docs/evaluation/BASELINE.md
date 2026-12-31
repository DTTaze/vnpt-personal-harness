# Baseline MinimalAgent · 2026-12-25

Điểm verifier trung bình trên **6 example** là **0,186117**. Sáu lượt dùng để tính mốc này có **66 lượt gọi model** và **448.481 token** đầu vào cộng đầu ra.

## Điểm từng example

| Example | Điểm verifier | Lượt gọi model | Token |
| --- | ---: | ---: | ---: |
| `d1.tra-cuu-doanh-so.s0001` | 0,0000 | 12 | 216.704 |
| `d2.tra-nhieu-ma.s0004` | 1,0000 | 6 | 9.652 |
| `d3.chuyen-du-lieu-cu.s0004` | 0,0000 | 12 | 25.548 |
| `d4.tong-tien-hoa-don.s0008` | 0,0000 | 12 | 16.501 |
| `d5.xep-lich-phong-van.s0001` | 0,0000 | 12 | 23.996 |
| `d6.huy-doi-don.s0002` | 0,1167 | 12 | 156.080 |
| **Điểm trung bình và tổng lượng sử dụng** | **0,186117** | **66** | **448.481** |

## Cách tính kết quả D4

Job toàn bộ example gặp `RateLimitError` ở D4 sau hai lần thử lại tự động. Harbor báo điểm trung bình **0,223340** trên 5 lượt hoàn tất không có lỗi. Kết quả cục bộ nằm tại `kit/jobs/minimal-baseline-20261225-095633/result.json`.

D4 được chạy lại riêng và hoàn tất với **0,0000** điểm, **12** lượt gọi model và **16.501** token. Điểm trung bình và tổng token trong bảng dùng kết quả chạy riêng của D4 cùng 5 lượt hợp lệ trong job toàn bộ. Kết quả cục bộ nằm tại `kit/jobs/minimal-baseline-20261225-095633-retry-d4/result.json`.

## Cấu hình để so sánh

- Agent `personal_harness.minimal_harness:MinimalAgent` dùng một công cụ `run_shell` và tối đa 12 lượt gọi model mỗi example. [Mã nguồn](../../src/personal_harness/minimal_harness.py)
- Model `vnptai-hackathon-2026/v-swift`. Job toàn bộ chạy tối đa 2 lượt song song. Job D4 chỉ chạy một lượt.
- SHA-256 của `minimal_harness.py` là `3f085f61c34b3a63d2720de41b74dd1330f6917a8cd09bb5262075ebb6a6b283`. SHA-256 của `trajectory.py` là `336f629c76a6897e8e1a7e20c430597bed2c56d6dc77b8c9247249362cc8f465`.

Chạy từ thư mục `kit/` với cấu hình gateway của đội.

```bash
track2 run -p tasks/examples --agent-import-path personal_harness.minimal_harness:MinimalAgent -n 2
track2 run -p tasks/examples/d4.tong-tien-hoa-don.s0008 --agent-import-path personal_harness.minimal_harness:MinimalAgent -n 1
```

## Thử tăng giới hạn lượt gọi model

Thử theo bước 4 lượt trên cùng 6 example và model `vnptai-hackathon-2026/v-swift`. Dừng ở ngưỡng đầu tiên có điểm `reward` trung bình không cao hơn ngưỡng trước. Các job mới chạy từng task một để giảm lỗi giới hạn tốc độ của gateway.

Harbor giới hạn pha agent ở 600 giây mỗi task. Harness dừng vòng gọi model và công cụ sau 595 giây để dành thời gian đóng kết nối. Pha dựng container và chạy verifier được Harbor tính riêng. Các lượt hợp lệ của mốc 12 hoàn tất pha agent trong tối đa 51,5 giây, nên có thể dùng mốc cũ để so sánh dù cấu hình cũ đặt 480 giây.

| Giới hạn lượt | Điểm trung bình | Lượt gọi model | Token | Pha agent dài nhất | Trial dài nhất |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 12 | 0,186117 | 66 | 448.481 | 51,5 giây | 83,6 giây |
| 16 | 0,205550 | 86 | 656.697 | 86,5 giây | 119,5 giây |
| 20 | 0,205550 | 106 | 1.177.922 | 199,6 giây | 235,3 giây |

Ở ngưỡng 16, D6 tăng từ 0,1167 lên 0,2333, còn năm task kia giữ nguyên điểm. Harbor tự thử lại D1 sau lỗi giới hạn tốc độ. [Kết quả ngưỡng 16](../../kit/jobs/minimal-turns-16/result.json)

Ở ngưỡng 20, cả sáu task giữ nguyên điểm của ngưỡng 16. Bảng dùng bốn lượt hợp lệ từ job chính và hai lượt chạy lại của D1 và D5 sau lỗi 429 và lỗi timeout từ gateway. Lần chạy lại chờ ít nhất 60 giây sau lỗi 429 và 5 giây sau timeout trước khi gửi lại cùng yêu cầu. Bảng tính token và thời lượng của sáu lượt hợp lệ ở mỗi ngưỡng. [Job chính ngưỡng 20](../../kit/jobs/minimal-turns-20/result.json), [job chạy lại D1 và D5](../../kit/jobs/minimal-turns-20-retry/result.json)

Dừng ở ngưỡng 20 và đặt mặc định `MAX_TURNS = 16`. Mốc 16 đạt cùng điểm với mốc 20 và dùng ít hơn 521.225 token trên sáu example.

## So sánh harness có công cụ đọc tệp ở 16 lượt

Hai cấu hình dùng model `vnptai-hackathon-2026/v-swift`, tối đa 16 lượt gọi model, giới hạn pha agent 600 giây và chạy từng task một. Mỗi cặp dùng cùng checksum task và cùng nội dung đề. Pha agent gồm thời gian gọi model và chạy công cụ. Thời gian trial gồm cả dựng container và chạy verifier.

| Example | Điểm cũ → mới | Pha agent cũ → mới (giây) | Cả trial cũ → mới (giây) |
| --- | ---: | ---: | ---: |
| `d1.tra-cuu-doanh-so.s0001` | 0,0000 → 0,0000 | 54,1 → 60,1 | 91,7 → 89,2 |
| `d2.tra-nhieu-ma.s0004` | 1,0000 → 1,0000 | 26,6 → 15,2 | 55,1 → 39,9 |
| `d3.chuyen-du-lieu-cu.s0004` | 0,0000 → 0,0000 | 32,3 → 44,5 | 64,2 → 81,5 |
| `d4.tong-tien-hoa-don.s0008` | 0,0000 → 0,0000 | 86,5 → 75,5 | 119,5 → 104,5 |
| `d5.xep-lich-phong-van.s0001` | 0,0000 → 0,0000 | 54,7 → 64,0 | 90,4 → 91,9 |
| `d6.huy-doi-don.s0002` | 0,2333 → 0,2333 | 75,5 → 57,3 | 109,7 → 84,4 |
| **Trung bình** | **0,205550 → 0,205550** | **55,0 → 52,8** | **88,4 → 81,9** |

Bảng dùng một lượt chấm hợp lệ cho mỗi task và cấu hình. D1 của harness mới lấy từ job chạy riêng sau khi job chính gặp timeout gateway. Trong các lượt hợp lệ mới, pha agent dài nhất là 75,5 giây và trial dài nhất là 104,5 giây. Tổng token đầu vào và đầu ra tăng từ 656.697 lên 772.311, khoảng 17,6%.

Tính cả các lượt thử lại, job cũ mất 10 phút 26 giây. Job mới cùng job chạy lại D1 mất tổng cộng 12 phút 51 giây. [Job cũ](../../kit/jobs/minimal-turns-16/result.json), [job mới](../../kit/jobs/file-tools-turns-16/result.json), [job chạy lại D1](../../kit/jobs/file-tools-turns-16-retry-d1/result.json)
