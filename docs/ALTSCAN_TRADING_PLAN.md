# Altscan — báo cáo tổng hợp và kế hoạch giao dịch có điều kiện

Ngày lập: 06/12/2026. Dựa trên: [ALTSCAN_BACKTEST.md](ALTSCAN_BACKTEST.md) (30 ngày, lệnh thật),
[ALTSCAN_RESEARCH.md](ALTSCAN_RESEARCH.md) (6 tháng, 535 hợp đồng kể cả đã huỷ niêm yết, ngoài mẫu).

> Đây là bộ quy tắc hệ thống rút ra từ backtest, không phải lời khuyên đầu tư. Số vốn, đòn bẩy và mức rủi ro chấp nhận
> do người dùng quyết định. Kết quả quá khứ không bảo đảm tương lai.

## 1. Kết luận chính

| Câu hỏi | Trả lời từ dữ liệu |
| --- | --- |
| HOT long (breakout + OI) có lợi thế? | **Không.** Ngoài mẫu 06→10/2026: −1.07%/lệnh sau phí (CI90 −1.45…−0.72), 2/6 tháng dương, tệ hơn vào ngẫu nhiên (−0.05%). Tháng 11 dương (+1–1.7%) vì ngưỡng được chọn trên chính tháng đó và thị trường thuận. |
| Bộ lọc OI, long/short, funding, bối cảnh thị trường có cứu HOT long? | Không: mọi biến thể long đều âm ngoài mẫu. Bỏ OI làm tín hiệu *ít tệ hơn*; L/S tài khoản thấp và taker mua mạnh hơi tốt hơn nhưng vẫn ≤ 0. |
| Có gì dương ổn định? | **R – đảo chiều**: short coin vừa HOT khi thị trường alt yếu (trung vị 7d nhóm chính < 0), TP 10% / SL 5% / tối đa 24h: **+0.56%/lệnh** ngoài mẫu (CI90 +0.28…+0.85), dương 6/6 tháng; nhưng **−0.34%** ở 07/11→06/12. Thoát TP20/SL10/72h: +1.01% (CI90 +0.52…+1.53) nhưng 4/6 tháng dương. |
| Short phá đáy, short quá mua, squeeze funding? | Âm hoặc ≈ 0 ngoài mẫu. |
| Rủi ro thống kê? | Đã thử ~17 chiến lược × 3 kiểu thoát + 14 biến thể giai đoạn → có rủi ro "chọn nhờ may". R cần xác nhận live trước khi dùng tiền. |

Vì sao HOT long thất bại: trong thị trường alt đi ngang hoặc giảm (06, 07, 10, 11/2026), cú phá đỉnh kèm OI tăng thường là
đỉnh ngắn hạn (long đuổi giá vào muộn, sau đó bị xả); chỉ những giai đoạn alt tăng đồng loạt mới thưởng cho breakout,
và ngay cả 08–09 (alt tăng) HOT long cũng chỉ ≈ 0.

## 2. Trạng thái bot hiện tại (đã triển khai)

- **HOT long**: vẫn báo để theo dõi thị trường, tin ghi rõ "backtest 6 tháng âm, không phải tín hiệu vào lệnh".
- **R – đảo chiều**: chạy **shadow** (`fade_mode="shadow"`): ghi DB mỗi khi có HOT trong thị trường alt yếu, tracker
  chấm theo short TP10/SL5/24h, kết quả trong báo cáo ngày (dòng 🧪). Digest có dòng trạng thái thị trường alt.
- **F (15m)** và **coin nhỏ**: shadow / chỉ digest như trước.

## 3. Lộ trình có điều kiện

| Giai đoạn | Thời gian | Hành động | Điều kiện chuyển tiếp |
| --- | --- | --- | --- |
| 0. Shadow | 2–4 tuần | Không giao dịch. Bot ghi R, tracker chấm. | ≥ 50 lệnh R đã chốt, TB/lệnh (sau 0.2% phí+trượt) > 0, tỉ lệ thắng ≥ 40% |
| 1. Demo OKX | 2 tuần | Signal Bot Demo, sub-account, gửi ENTER_SHORT/EXIT theo R | PnL demo cùng dấu với tracker, sai lệch khớp lệnh < 0.3%/lệnh |
| 2. Tiền thật nhỏ | 4 tuần | Sub-account vốn nhỏ, rủi ro 0.25–0.5%/lệnh | Drawdown < 10%, TB/lệnh > 0 sau phí thật |
| 3. Quy mô chuẩn | — | Rủi ro ≤ 1%/lệnh | Đánh giá lại hằng tuần |

Nếu giai đoạn 0 cho TB/lệnh ≤ 0 → **dừng R**, giữ bot làm công cụ quan sát thị trường.

## 4. Bộ quy tắc R (khi được bật)

- **Vào lệnh (short)**: coin nhóm chính (top 300 volume, ≥ $2M/24h) vừa đạt HOT (B ≥ 85 và giá 24h < +30%, hoặc X ≥ 70)
  **và** trung vị % thay đổi 7 ngày của nhóm chính < 0. Một coin tối đa 1 lệnh R mỗi 6 giờ.
- **Thoát**: chốt lời khi giá giảm 10%, cắt lỗ khi tăng 5%, đóng sau 24 giờ nếu chưa chạm mức nào.
- **Khối lượng**: rủi ro cố định x% vốn mỗi lệnh → danh nghĩa = vốn × x% / 5%. Ví dụ x = 0.5% → mỗi lệnh 10% vốn danh nghĩa.
- **Giới hạn**: tối đa 10 vị thế đồng thời, tổng danh nghĩa ≤ 3× vốn, ngừng vào lệnh mới trong ngày khi lỗ ngày ≥ 3% vốn,
  ngừng hệ thống khi drawdown ≥ 15% để xem lại.
- **Không** dùng cho coin nhóm nhỏ, không bình quân giá, không dời cắt lỗ.

## 5. Rủi ro riêng của short altcoin

- Short squeeze: coin vừa pump có thể bật tiếp mạnh, cắt lỗ 5% có thể trượt qua khi giá nhảy — backtest đã khớp ở giá mở
  khi gap, nhưng sàn có thể trượt hơn khi thanh khoản mỏng.
- Funding: coin HOT thường có funding âm → **short phải trả funding** (đã tính theo từng kỳ thật trong backtest).
- Rủi ro sàn: huỷ niêm yết, giới hạn vị thế, đổi luật funding 1h/4h.

## 6. Việc tiếp theo

1. Theo dõi báo cáo ngày (dòng 🧪 R) 2–4 tuần.
2. Khi đạt điều kiện giai đoạn 0 → nối OKX Signal Bot Demo (cần signalToken Demo, đăng ký IP VPS với OKX support).
3. Tải thêm dữ liệu (12 tháng+) và chạy lại `python -m altscan.research --rebuild` mỗi tháng để kiểm tra R còn hiệu lực.
