# Altscan — backtest lệnh thật (Phase 1)

Tín hiệu HOT nhóm chính 2026-11-07 → 2026-12-05 (UTC), 287 tín hiệu sau cooldown 6h. Long, vào ở giá đóng nến 1h tín hiệu. Phí taker 0.05%/chiều, trượt giá 0.05%/chiều (coin nhỏ 0.2%), funding thực tế theo từng kỳ 8h.
Trong một nến, dừng lỗ được xét trước chốt lời (bảo thủ); giá mở cửa nhảy qua mức thì khớp ở giá mở. Tạo bởi `python -m altscan.backtest`.

## 1. So sánh quy tắc thoát lệnh (mỗi lệnh, %, sau mọi chi phí)

| rule | n | win% | TB/lệnh% | trung vị% | lãi TB% | lỗ TB% | PF | giữ TB h | phí+trượt% | funding% |
|---|---|---|---|---|---|---|---|---|---|---|
| TP20/SL10 72h | 271 | 39.5 | 1.04 | -6.91 | 16.04 | -8.75 | 1.2 | 31.4 | 0.1 | 0.37 |
| Time 12h (SL15) | 287 | 33.4 | 0.74 | -2.63 | 15.74 | -6.81 | 1.16 | 11.2 | 0.1 | 0.37 |
| Trail +15%/10% SL10 72h | 271 | 41.0 | 0.67 | -5.67 | 14.21 | -8.72 | 1.13 | 30.6 | 0.1 | 0.31 |
| TP30/SL10 72h | 271 | 33.6 | 0.56 | -8.61 | 18.88 | -8.7 | 1.1 | 35.9 | 0.1 | 0.51 |
| TP30/SL10 24h | 285 | 32.6 | 0.41 | -4.16 | 15.8 | -7.04 | 1.09 | 16.7 | 0.1 | 0.38 |
| TP20/SL10 24h | 285 | 35.4 | 0.35 | -3.63 | 13.81 | -7.04 | 1.08 | 15.6 | 0.1 | 0.27 |
| TP20/SL6 72h | 271 | 25.8 | 0.15 | -6.19 | 17.61 | -5.93 | 1.03 | 16.1 | 0.1 | 0.22 |
| Time 24h (SL15) | 285 | 30.9 | 0.12 | -3.87 | 18.34 | -8.02 | 1.02 | 21.2 | 0.1 | 0.6 |
| Trail +10%/8% SL10 72h | 271 | 44.6 | 0.08 | -3.4 | 11.08 | -8.79 | 1.02 | 26.0 | 0.1 | 0.21 |
| ATR SL2.5/TP5 72h | 271 | 33.9 | -0.04 | -6.2 | 15.96 | -8.27 | 0.99 | 24.8 | 0.1 | 0.33 |
| Time 72h (SL15) | 271 | 31.4 | -0.05 | -6.91 | 23.54 | -10.83 | 0.99 | 55.4 | 0.1 | 1.01 |
| ATR SL1.5/TP5 72h | 271 | 23.2 | -0.09 | -4.43 | 17.38 | -5.38 | 0.98 | 11.4 | 0.1 | 0.23 |
| TP15/SL7.5 72h | 271 | 34.3 | -0.14 | -7.42 | 13.13 | -7.07 | 0.97 | 20.5 | 0.1 | 0.23 |
| TP20/SL6 24h | 285 | 27.4 | -0.14 | -6.15 | 14.39 | -5.61 | 0.97 | 10.3 | 0.1 | 0.17 |
| ATR SL2.5/TP8 72h | 271 | 28.8 | -0.19 | -6.74 | 20.22 | -8.44 | 0.97 | 29.3 | 0.1 | 0.35 |

Rule tốt nhất trên toàn bộ dữ liệu: **TP20/SL10 72h** · TB/lệnh +1.04% (khoảng tin cậy 90% bootstrap: -0.21% → +2.37%) · lý do thoát: {'stop': 137, 'target': 78, 'time': 56}.

## 2. Walk-forward (chống chọn quá khớp)

| cách | rule chọn | TB/lệnh khi chọn% | TB/lệnh khi kiểm% | n kiểm | trung vị mọi rule khi kiểm% |
|---|---|---|---|---|---|
| chọn trên nửa đầu → kiểm trên nửa sau | TP20/SL10 72h | 0.93 | 1.15 | 132 | -0.3 |
| chọn trên nửa sau → kiểm trên nửa đầu | Time 72h (SL15) | 2.26 | -2.25 | 139 | -0.31 |

Đọc: nếu rule chọn trên một nửa vẫn dương ở nửa còn lại thì lợi thế có khả năng là thật; nếu âm hoặc thấp hơn trung vị các rule thì kết quả 'rule tốt nhất' chủ yếu do may.

Rule cố định theo từng nửa (trung vị TB/lệnh của mọi rule: nửa đầu -0.31%, nửa sau -0.30%):

| rule | giai đoạn | n | win% | TB/lệnh% | trung vị% | lãi TB% | lỗ TB% | PF | giữ TB h | phí+trượt% | funding% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| TP20/SL10 72h | nửa đầu | 139 | 38.1 | 0.93 | -8.25 | 16.82 | -8.87 | 1.17 | 28.8 | 0.1 | 0.33 |
| TP20/SL10 72h | nửa sau | 132 | 40.9 | 1.15 | -5.23 | 15.27 | -8.62 | 1.23 | 34.2 | 0.1 | 0.4 |

## 3. Sai lệch survivorship

Xếp hạng theo volume hôm nay ưu ái coin vừa pump trong tháng; bot live luôn xếp hạng tại thời điểm quét, nên dòng đầu mới là kỳ vọng thực tế.

| universe | n | win% | TB/lệnh% | trung vị% | lãi TB% | lỗ TB% | PF | giữ TB h | phí+trượt% | funding% |
|---|---|---|---|---|---|---|---|---|---|---|
| top 300 tại thời điểm tín hiệu (chính) | 271 | 39.5 | 1.04 | -6.91 | 16.04 | -8.75 | 1.2 | 31.4 | 0.1 | 0.37 |
| top 300 theo volume hôm nay (có survivorship) | 206 | 42.2 | 1.8 | -5.02 | 16.2 | -8.73 | 1.36 | 31.7 | 0.1 | 0.35 |

## 3b. Tập tín hiệu

| tập tín hiệu | rule | n | win% | TB/lệnh% | trung vị% | lãi TB% | lỗ TB% | PF | giữ TB h | phí+trượt% | funding% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| HOT (quy tắc live) | TP20/SL10 72h | 271 | 39.5 | 1.04 | -6.91 | 16.04 | -8.75 | 1.2 | 31.4 | 0.1 | 0.37 |
| chỉ X≥70 | TP20/SL10 72h | 229 | 40.2 | 1.13 | -5.78 | 15.8 | -8.72 | 1.22 | 32.5 | 0.1 | 0.34 |
| chỉ B≥85 & 24h<30% | TP20/SL10 72h | 215 | 37.2 | 0.61 | -7.62 | 16.37 | -8.73 | 1.11 | 28.5 | 0.1 | 0.38 |

## 4. Độ nhạy: vào lệnh trễ và chi phí

| trễ (nến 1h) | n | win% | TB/lệnh% | trung vị% | lãi TB% | lỗ TB% | PF | giữ TB h | phí+trượt% | funding% |
|---|---|---|---|---|---|---|---|---|---|---|
| 0.0 | 271.0 | 39.5 | 1.04 | -6.91 | 16.04 | -8.75 | 1.2 | 31.4 | 0.1 | 0.37 |
| 1.0 | 271.0 | 38.0 | 0.57 | -6.55 | 15.39 | -8.52 | 1.11 | 35.4 | 0.1 | 0.31 |
| 2.0 | 270.0 | 34.4 | -0.07 | -7.46 | 15.73 | -8.37 | 0.99 | 36.4 | 0.1 | 0.41 |

| chi phí | n | win% | TB/lệnh% | trung vị% | lãi TB% | lỗ TB% | PF | giữ TB h | phí+trượt% | funding% |
|---|---|---|---|---|---|---|---|---|---|---|
| chỉ giá (0 phí, 0 funding) | 271 | 38.7 | 0.87 | -10.0 | 16.3 | -8.88 | 1.16 | 31.4 | 0.0 | -0.0 |
| phí + trượt, bỏ funding | 271 | 38.0 | 0.67 | -10.19 | 16.39 | -8.97 | 1.12 | 31.4 | 0.1 | -0.0 |
| cơ sở (phí + trượt + funding) | 271 | 39.5 | 1.04 | -6.91 | 16.04 | -8.75 | 1.2 | 31.4 | 0.1 | 0.37 |
| phí + trượt ×2, có funding | 271 | 39.5 | 0.84 | -7.1 | 15.82 | -8.94 | 1.15 | 31.4 | 0.2 | 0.37 |

## 5. Danh mục (vốn 1.0, ≤1× vốn/vị thế, tổng ≤3× vốn, dừng vào lệnh khi lỗ ngày ≥3%)

Rủi ro x%/lệnh = mất x% vốn nếu chạm dừng lỗ (TP20/SL10 → mỗi lệnh dùng 10x% vốn danh nghĩa).

| cấu hình | rule | lệnh | bỏ qua (đầy/gross/lỗ ngày) | lãi % | maxDD % | Sharpe | Sortino | notional TB ×vốn |
|---|---|---|---|---|---|---|---|---|
| 0.5%/lệnh · tối đa 5 vị thế | TP20/SL10 72h | 97 | 174/0/0 | 4.0 | -7.4 | 2.27 | 3.46 | 0.05 |
| 0.5%/lệnh · tối đa 10 vị thế | TP20/SL10 72h | 170 | 91/0/10 | 12.0 | -9.8 | 4.3 | 6.09 | 0.05 |
| 0.5%/lệnh · tối đa 15 vị thế | TP20/SL10 72h | 209 | 44/0/18 | 16.1 | -8.9 | 4.92 | 6.93 | 0.05 |
| 1%/lệnh · tối đa 5 vị thế | TP20/SL10 72h | 92 | 162/0/17 | 11.2 | -12.6 | 3.26 | 4.93 | 0.1 |
| 1%/lệnh · tối đa 10 vị thế | TP20/SL10 72h | 155 | 80/0/36 | 15.8 | -15.8 | 3.27 | 4.53 | 0.1 |
| 1%/lệnh · tối đa 15 vị thế | TP20/SL10 72h | 195 | 41/0/35 | 41.5 | -13.5 | 6.14 | 8.34 | 0.11 |
| 2%/lệnh · tối đa 5 vị thế | TP20/SL10 72h | 83 | 142/0/46 | 33.9 | -22.9 | 4.98 | 7.26 | 0.21 |
| 2%/lệnh · tối đa 10 vị thế | TP20/SL10 72h | 148 | 73/0/50 | 45.2 | -23.3 | 4.44 | 6.25 | 0.22 |
| 2%/lệnh · tối đa 15 vị thế | TP20/SL10 72h | 177 | 43/0/51 | 65.4 | -23.7 | 5.2 | 7.02 | 0.25 |

![Đường vốn](img/altscan_backtest_equity.png)

## Giới hạn

- Chỉ ~30 ngày (giới hạn OI của Binance), một giai đoạn thị trường; số lệnh ít nên khoảng tin cậy rộng.
- Universe là coin đang thanh khoản hôm nay (survivorship). Vào lệnh ở giá đóng nến giả định khớp đủ khối lượng.
- Ngưỡng HOT được chọn trên cùng dữ liệu (in-sample). Phase 2 mở rộng 6–12 tháng (Binance Vision) để kiểm ngoài mẫu.
