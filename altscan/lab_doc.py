"""Markdown text of docs/QUANT_LAB.md (tables come from altscan.lab_report)."""

from __future__ import annotations

import pandas as pd


def render(v: dict, fmt, t, LABEL) -> str:
    F, ENS, PT, pyr = v["F"], v["ENS"], v["PT"], v["pyr"]
    ens = ENS.copy()
    ens.index = [LABEL.get(i, i) for i in ens.index]
    ens.index.name = "chiến lược (TB mọi biến thể)"
    regs = v["regs"]
    down = v["down"].rename(index=LABEL).to_frame("% TB ngày BTC < −3%")
    down.index.name = "chiến lược"
    rule = ", ".join(LABEL.get(n, n) for n in v["direc"])
    return f"""# Quant lab — tìm chiến lược crypto có lợi thế thật (2021 → 12/2026)

Tạo bởi `python -m altscan.lab_run` rồi `python -m altscan.lab_report` (cập nhật 08/12/2026).
Mã: `altscan/lab_panel.py` (dữ liệu), `lab_engine.py` (backtest theo trọng số), `lab_strats.py` (các họ chiến lược),
`lab_report.py` (kiểm định). Nghiên cứu trước về breakout/HOT: [ALTSCAN_CYCLES.md](ALTSCAN_CYCLES.md).

## 1. Kết luận

- **Đáng giữ (lợi thế qua được kiểm tra ngoài mẫu):** trend theo EMA trên **BTC** và **ETH** (khung ngày, giữ vài tuần),
  và **momentum chéo** (long 10–20 coin mạnh nhất 30 ngày, short 10–20 coin yếu nhất, đổi rổ mỗi tuần, chỉ coin có trên OKX).
  Mỗi cái riêng lẻ chỉ SR ≈ 0.5–0.9 và có năm lỗ (2022). Ghép lại vì gần như không tương quan → danh mục B
  SR ≈ 1.0, lỗ sâu nhất ≈ −19% ở mức biến động 16%/năm; 2025–2026 (dữ liệu chưa dùng để chọn) SR ≈ 1.6.
- **Cash & carry** (short perp + mua spot ăn funding): con số đẹp (13%/năm) chỉ có khi cho phép mọi coin top 50 Binance —
  phần lớn là coin nhỏ **không có spot trên OKX**. Bản giao dịch được trên OKX chỉ lãi trong năm bull (2023–2024: +5…12%),
  **≈ 0 trong 2025–2026**. Dùng như chỗ để tiền nhàn rỗi khi funding cao, không phải nguồn lãi chính.
- **Không có lợi thế sau phí** (đừng làm): mọi thứ ngắn hạn — đảo chiều 1–5 ngày, short coin vừa pump 24h, fade funding cực đoan,
  carry funding chéo, cặp đôi z-score, chọn giờ/thứ trong tuần để giữ BTC, low-vol, đổi alt/BTC theo xu hướng tỉ số.
  Phí + trượt + funding ăn hết, hoặc lợi thế giá vốn đã âm. Short coin mới niêm yết có lãi trung bình nhưng lỗ sâu −88% → không dùng.
- Đòn bẩy không tạo ra lợi thế: chiến lược ngắn hạn âm thì đòn bẩy chỉ làm cháy nhanh hơn. Với chiến lược có lợi thế,
  đòn bẩy hợp lý là để danh mục đạt ~20–30% biến động/năm (×1.5–2 so với bảng), chấp nhận lỗ sâu ~−30…−40%.

## 2. Dữ liệu và cách kiểm tra

- 670 hợp đồng perp USDT từng giao dịch trên Binance (kể cả coin đã chết), nến 1h + funding thật, 01/2021 → 06/12/2026.
  BTC/ETH tải thêm từ Binance Vision. Universe mỗi ngày: top N theo volume 30 ngày, ≥ 30 ngày tuổi.
- Chi phí mỗi chiều: phí taker 0.05% + trượt theo thanh khoản (≥ $500M/ngày 0.02%, ≥ $50M 0.05%, còn lại 0.15%).
  Funding trả/nhận theo giờ thật. Cash & carry tính phí ×3 (thêm chân spot 0.1%).
- Kiểm tra (để tránh "khớp ngưỡng cho vài coin thắng" như lần trước):
  1. **Ensemble không chọn tham số**: lấy trung bình mọi biến thể của một họ (ví dụ trend BTC = TB của EMA 20/50/100/200 × long-short/long-flat).
  2. **Thiết kế 2021-03 → 2024-12, holdout 2025-01 → 2026-12**: luật chọn danh mục chỉ nhìn giai đoạn thiết kế.
  3. **Walk-forward** chọn tham số tốt nhất 365 ngày trước, giữ 91 ngày (cột WF). Thường kém ensemble → tham số tốt nhất không ổn định.
  4. **Phí ×2**, tách theo regime / tháng / thứ / giờ, tương quan với BTC.
- Đã thử {int(F["số biến thể"].sum())} biến thể trong {len(F)} họ. Với ngần ấy lần thử, SR in-sample ~0.9 có thể chỉ do may;
  chỉ tin cái gì dương ở cả hai giai đoạn và ở mức ensemble.
- Đối chiếu funding OKX vs Binance (3 tháng gần nhất, 20 coin lớn): gần như bằng nhau (BTC 5.3% vs 5.5%/năm).

## 3. Tổng kết theo họ chiến lược

SR = Sharpe năm hoá (lợi nhuận ngày, sau mọi chi phí, 1× gross). WF = walk-forward chọn tham số.

{fmt(F)}

### Ensemble: giai đoạn thiết kế vs holdout

{fmt(ens)}

### Phí ×2

{t(v["stress"])}

### Lãi đến từ đâu (%/năm ở 1× gross, cả kỳ)

{t(v["DEC"])}

Đọc bảng: carry funding chéo nhận +59%/năm funding nhưng mất −45% vì coin funding cao tiếp tục tăng; short coin pump 24h thắng
về giá (+20%) nhưng trả −52% funding (coin pump funding âm sâu); đảo chiều ngắn hạn mất −49%/năm phí.

## 4. Theo giai đoạn thị trường (%/năm trung bình trong các ngày thuộc giai đoạn)

BTC tăng/giảm: giá so với SMA200 và SMA50 so với SMA200. Alt mạnh hơn BTC: trung vị % 30 ngày của top 50 alt hơn BTC > 5 điểm
(yếu hơn: < −10). Vol: biến động 30 ngày của BTC theo tercile (chỉ dùng dữ liệu đến hôm đó). Đi ngang: BTC 30 ngày trong ±5%.

{t(regs["trend"])}

{t(regs["alt"])}

{t(regs["vol"])}

{t(regs["chop"])}

Điểm chính: trend BTC/ETH kiếm nhiều nhất ở giai đoạn chuyển tiếp và khi có xu hướng, gần như 0 khi đi ngang, lỗ khi vol cực cao.
Momentum chéo tốt khi alt mạnh hơn BTC và khi đi ngang, lỗ nặng khi vol cực cao (đảo chiều đột ngột) — đó là lúc trend
cũng lỗ, nên giảm đòn bẩy khi BTC vol 30 ngày vào nhóm cao.

## 5. Theo năm, tháng, thứ, giờ

{t(v["yr"])}

{t(v["mo"])}

{t(v["wd"])}

Không thấy mùa vụ ổn định: dấu theo tháng/thứ đổi giữa các chiến lược và nhiễu lớn (mỗi ô chỉ ~25–90 ngày).
Kiểm tra trực tiếp "chỉ giữ BTC vào giờ/thứ tốt (chọn walk-forward)" thua sau phí (bảng mục 3).

Lợi nhuận trung bình BTC theo giờ (bp/giờ, UTC; giờ VN = UTC+7):

{fmt(v["H"])}

21–22 UTC (4–5 giờ sáng VN) dương 4/6 năm, ~+2.5 bp/giờ — nhỏ hơn nhiều so với phí một vòng (~14 bp), không giao dịch được.

## 6. Tương quan

![Tương quan](img/quantlab_corr.png)

Trend BTC, ETH, rổ top 20 tương quan cao với nhau (0.6–0.7) — coi là một nguồn. Momentum chéo, cash & carry gần như
không tương quan với trend và với BTC (|ρ| < 0.1) → ghép được. Ngày BTC giảm > 3%:

{t(down)}

## 7. Danh mục

Mỗi chiến lược được scale theo biến động 60 ngày gần nhất để đạt 20%/năm (tối đa ×3), rồi chia đều.
A dùng luật cố định trước holdout: ensemble giao dịch được trên OKX có SR 2021–24 > 0.3 ({rule}).
B bỏ hai thành phần yếu/rủi ro của A — có nhìn kết quả nên coi holdout của B là lạc quan hơn A.

{fmt(PT)}

{fmt(pyr)}

![Đường vốn](img/quantlab_equity.png)

Với tài khoản $3,000 (B, biến động mục tiêu 16%/năm): kỳ vọng thô ~+15%/năm ≈ $450, năm xấu (như 2022) ~−10%.
Muốn ~25–30%/năm thì ×1.7 đòn bẩy, chấp nhận lỗ sâu ~−30%. Momentum chéo cần ~20 vị thế (10 long + 10 short, ~$150 mỗi lệnh
ở 1× gross) và đổi rổ mỗi tuần; trend BTC/ETH chỉ 2 vị thế, đổi khi giá cắt EMA.

## 8. Giới hạn — chưa mô hình

- Lọc "có trên OKX" dùng danh sách OKX hôm nay (từ ngày niêm yết): coin OKX đã gỡ bị thiếu → momentum OKX có thể hơi lạc quan.
- Trọng số giữ cố định giữa các lần đổi (không trôi theo giá); không có stop-loss; không mô hình thanh lý — ở 1–2× gross
  với ký quỹ isolated cho từng chân thì rủi ro thanh lý thấp nhưng không bằng 0 với coin nhỏ.
- Cash & carry: không mô hình chênh lệch giá spot–perp lúc vào/ra (basis) và phí rút/chuyển ví.
- Chưa có OI / long-short nhiều năm (chỉ có 6 tháng, nghiên cứu trước thấy không thêm lợi thế).

## 9. Bước tiếp theo đề xuất

1. Chạy giấy (paper/demo OKX) danh mục B 4–8 tuần: tín hiệu tính lúc 07:00 VN mỗi ngày (trend) và thứ Hai (momentum).
2. Thêm bộ lọc vol: khi BTC vol 30 ngày ở nhóm cao, giảm một nửa quy mô (phải kiểm walk-forward trước khi dùng).
3. Cash & carry bản OKX: chỉ bật khi funding TB 7 ngày của coin lớn > 0.03%/ngày (~11%/năm).
"""
