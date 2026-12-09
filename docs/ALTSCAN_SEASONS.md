# Altscan — Bốn mùa BTC: báo mùa, việc nên làm, lọc long/short

Code: `altscan/seasons.py` (live), gắn vào `altscan/run.py`, lệnh chat trong `altscan/chatcmd.py`, cấu hình `altscan/config.py`
(`season_*`). Nghiên cứu gốc: [QUANT_LAB_SEASONS.md](QUANT_LAB_SEASONS.md) (trend/momentum theo mùa),
[QUANT_LAB_ALTS.md](QUANT_LAB_ALTS.md) (futures chỉ alt, chỉ số alt). Tạo 08/12/2026.

## Mùa

Nến ngày BTC đã đóng, SMA (bộ phụ 20/100 chỉ để tham khảo):

| mùa | điều kiện | dài TB | BTC %/năm trong mùa |
|---|---|---|---|
| 🌱 Xuân | giá > SMA200, SMA50 < SMA200 | ~11 ngày | +136 |
| ☀️ Hạ | giá > SMA200, SMA50 > SMA200 | ~51 ngày | +23 |
| 🍂 Thu | giá < SMA200, SMA50 > SMA200 | ~7 ngày | −66 |
| ❄️ Đông | giá < SMA200, SMA50 < SMA200 | ~55 ngày | +10 |

## Bằng chứng cho bộ lọc (2021-03 → 2026-12, sau phí/trượt/funding)

HOT long = luật altscan TP +20% / SL −10% / 72h, ~4.000 lệnh giả lập (`data/altscan/cycles_result.pkl`).
Short R = short HOT khi alt trung vị 7 ngày < 0, luật cũ TP10/SL5 24h (bản live thêm L/S ≥ 2 và ATR 4/2 — chưa kiểm theo mùa).
t = thống kê t gom theo ngày vào lệnh.

| mùa | HOT long %/lệnh (n, t) | 21–24 / 25–26 | short R %/lệnh (n, t) | 21–24 / 25–26 | rổ alt %/năm | trend BTC %/năm | momentum %/năm |
|---|---|---|---|---|---|---|---|
| Xuân | −1.67 (308, −2.7) | −1.69 / −1.64 | −0.03 (67, 0.0) | −0.58 / +0.38 | +216 | +174 | +76 |
| Hạ | −0.79 (1903, −2.6) | −0.81 / −0.77 | **+0.45** (737, 1.5) | +0.42 / +0.49 | −68 | +6 | +24 |
| Thu | −0.14 (153, 0.2) | +0.19 / −0.40 | −0.93 (73, −0.9) | −2.30 / +0.72 | +52 | +85 | +5 |
| Đông | −0.26 (1642, −1.3) | +0.18 / −0.69 | −0.21 (670, −0.5) | −0.05 / −0.30 | +3 | +15 | +10 |

- **Long HOT âm ở mọi mùa.** Bộ lọc chỉ chặn hai mùa tệ nhất (Xuân, Hạ: t ≤ −2.6). Ở Thu/Đông vẫn gần hoà hoặc âm nhẹ.
- Rổ alt mùa Xuân +216%/năm nhưng long HOT mùa Xuân −1.7%/lệnh: lợi nhuận alt đầu chu kỳ đến từ **giữ rổ coin lớn**,
  không phải đuổi breakout.
- Short R chỉ dương ở Hạ (cả hai giai đoạn). Xuân/Thu ít mẫu và âm ở 2021–24 → chặn.
- Ngoại lệ: funding alt trung vị < −2%/năm (short đông) → cho long mọi mùa (rổ alt +149%/năm khi funding alt âm).

## Backtest bộ lọc gộp (`python -m altscan.season_bt`)

Cùng lệnh giả lập 2021-03 → 2026-12, mỗi lệnh cùng khối lượng, sau phí/trượt/funding. Ngoại lệ funding dùng funding alt TB 7 ngày.
"Tổng" = cộng dồn %/lệnh, không phải lãi trên vốn.

| | lệnh/ngày | win% | TB %/lệnh | CI90 | tổng % |
|---|---|---|---|---|---|
| Long không lọc | 2.05 | 36 | −0.62 | −1.06…−0.31 | −2476 |
| Long lọc mùa | 0.92 | 38 | −0.24 | −0.80…+0.21 | −439 |
| Long bị chặn | 1.13 | 34 | −0.92 | −1.41…−0.40 | −2036 |
| Short không lọc | 0.79 | 44 | +0.08 | −0.21…+0.32 | +125 |
| Short lọc mùa | 0.72 | 44 | +0.14 | −0.15…+0.43 | +195 |
| Cả hai không lọc | 2.84 | 38 | −0.42 | −0.68…−0.20 | −2351 |
| Cả hai lọc mùa | 1.64 | 41 | −0.08 | −0.38…+0.22 | −245 |

| | 2021–24 không lọc → lọc | 2025–26 không lọc → lọc |
|---|---|---|
| Long %/lệnh | −0.50 → +0.19 | −0.77 → −0.66 |
| Short %/lệnh | +0.06 → +0.24 | +0.10 → +0.06 |

- Bộ lọc cắt ~85% số lỗ cộng dồn: lệnh bị chặn rõ ràng âm (−0.9%/lệnh, CI hoàn toàn < 0).
- Nhưng phần còn lại vẫn ≈ hoà (−0.08%/lệnh, CI chứa 0), không thành chiến lược có lãi.
- Luật chặn được chọn từ chính dữ liệu này (cả 2025–26) → không phải kiểm tra ngoài mẫu. Ở 2025–26 long lọc chỉ đỡ
  hơn chút (−0.77 → −0.66) — long HOT vẫn lỗ trong thị trường hiện tại.
- Theo năm (long, tổng %): 2023 −233 → +145, 2024 −483 → +416, 2025 −794 → −117; 2022 và 2026 không đổi
  (toàn Đông/Thu, không chặn gì).

## Bot làm gì

| việc | khi nào | ở đâu |
|---|---|---|
| Tính mùa + bối cảnh (trend EMA BTC/ETH, % alt trên EMA50, alt−BTC 30d, funding alt, vol BTC, top/bottom momentum 30d coin OKX) | vòng quét đầu tiên mỗi ngày UTC (~07:00 VN) | `SeasonCache` trong `run.cycle`, lưu meta `season_ctx` |
| Tin **đổi mùa** (mùa 50/200 khác lần trước) | ngay khi đổi | `season_alert_change` |
| Bản tin mùa (nên làm, lưu ý hôm nay, momentum, trạng thái bộ lọc) | sau báo cáo 08:00 VN | `format_season` |
| Nhãn mùa trên mỗi tin HOT / R | mỗi tin | `season_tag` |
| Lọc: tín hiệu ngược mùa không gửi, không vào lệnh tự động, lưu shadow `SL`/`SR` để tracker so sánh | mỗi vòng | `season_filter="block"` |
| Chat `mùa` hoặc `/mua` | bất cứ lúc nào | đọc meta `season_msg` |

Cấu hình (`altscan/config.py`):

```python
season_filter = "block"                  # "tag" = gửi hết, chỉ gắn nhãn; "off" = tắt
season_long_allow = ("Thu", "Đông")
season_short_allow = ("Hạ", "Đông")
season_long_if_neg_funding = True        # funding alt < −2%/năm → cho long mọi mùa
season_alert_change = True
```

Lệnh:

```bash
PYTHONPATH=. .venv/bin/python -m altscan.seasons                 # in bản tin mùa (không gửi)
PYTHONPATH=. .venv/bin/python -m altscan.run --once --dry-run --daily --no-chat --db /tmp/x.db
PYTHONPATH=. .venv/bin/python -m unittest tests.test_altscan_seasons
```

## Giới hạn

- Mùa dựa trên SMA nên báo trễ; Xuân/Thu ngắn (7–11 ngày), ít đợt (13–18) → số liệu hai mùa này nhiễu.
- Bộ lọc short dựa trên luật R cũ; theo dõi shadow `SR` vs `R` live trước khi tin.
- Khuyến nghị trend BTC/ETH và momentum là của danh mục B ([QUANT_LAB.md](QUANT_LAB.md)); bot không tự đặt lệnh cho chúng.
