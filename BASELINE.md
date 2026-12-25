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

- Agent `personal_harness.minimal_harness:MinimalAgent` dùng một công cụ `run_shell` và tối đa 12 lượt gọi model mỗi example. [Mã nguồn](src/personal_harness/minimal_harness.py)
- Model `vnptai-hackathon-2026/v-swift`. Job toàn bộ chạy tối đa 2 lượt song song. Job D4 chỉ chạy một lượt.
- SHA-256 của `minimal_harness.py` là `3f085f61c34b3a63d2720de41b74dd1330f6917a8cd09bb5262075ebb6a6b283`. SHA-256 của `trajectory.py` là `336f629c76a6897e8e1a7e20c430597bed2c56d6dc77b8c9247249362cc8f465`.

Chạy từ thư mục `kit/` với cấu hình gateway của đội.

```bash
track2 run -p tasks/examples --agent-import-path personal_harness.minimal_harness:MinimalAgent -n 2
track2 run -p tasks/examples/d4.tong-tien-hoa-don.s0008 --agent-import-path personal_harness.minimal_harness:MinimalAgent -n 1
```
