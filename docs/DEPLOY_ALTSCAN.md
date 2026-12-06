# Altscan — quét 300 altcoin → Telegram

Bot quét top ~300 coin perp USDT-M trên Binance Futures, 15 phút một lần, chấm 3 điểm và bắn tín hiệu về Telegram.
Dự kiến chạy khoảng 2 tháng trong sóng altcoin, xong thì xoá VPS.

| Điểm | Ý nghĩa | Thành phần |
| --- | --- | --- |
| **A** Gom hàng sớm | giá nén, OI tăng khi giá đi ngang | BB 4h hẹp, OI 24h ↑, volume 24h ↑, funding ≤ 0, biên độ 7d hẹp |
| **B** Breakout | phá đỉnh có volume | đóng trên đỉnh 72h/7d, volume 1h ×, OI 4h ↑, nến đóng gần đỉnh |
| **C** Mạnh vs BTC | dẫn dắt | hạng RS vs BTC 24h/3d/7d, EMA20>50 4h, RSI 4h 55–75 |
| **X** Tổng hợp | | 0.5·max(A,B) + 0.2·min(A,B) + 0.3·C − phạt (funding nóng, đã chạy +30%, RSI>80) |

**HOT (gửi ngay):** B ≥ 85 và giá 24h < +30%, **hoặc** X ≥ 70. Mỗi coin cách nhau ít nhất 6h. Ngưỡng hiệu chỉnh trong
[ALTSCAN_CALIBRATION.md](ALTSCAN_CALIBRATION.md): khoảng 8 tín hiệu/ngày, 31% đạt +20% trước −10% trong 72h (nền 8%).
**Digest** 4h/lần (top X + top 5 mỗi loại + nhóm ngành nóng). **Báo cáo ngày** 08:00 VN (hiệu quả tín hiệu live).

Mã nguồn: `altscan/` (universe, features, score, scan, alerts, store, tracker, run, calibrate) +
`data_loaders/binance_futures.py`. Tin Telegram qua `notify/telegram.py`.

## Chạy trên Mac

```bash
PYTHONPATH=. .venv/bin/python -m altscan.run --once --dry-run --top 30   # 1 vòng, in bảng + tin mẫu
PYTHONPATH=. .venv/bin/python -m altscan.run --stats                     # thống kê tín hiệu trong DB
PYTHONPATH=. .venv/bin/python -m altscan.calibrate --refresh             # hiệu chỉnh lại trên 30 ngày mới nhất
PYTHONPATH=. .venv/bin/python -m unittest tests.test_altscan
```

DB: `data/altscan/altscan.db` (gitignored). Tuỳ chọn `ALTSCAN_TELEGRAM_CHAT_ID` để gửi vào chat khác bot OI.

## Deploy VPS (khoảng $6/tháng)

1. Tạo VPS **Ubuntu 24.04, 1 vCPU / 1 GB, Singapore** (Vultr hoặc DigitalOcean) và gắn SSH key của Mac.
   Không dùng region Mỹ: Binance trả 451.
2. Trên Mac, từ thư mục `Trading-bot/`:
   ```bash
   deploy/altscan/push.sh root@<IP> --env
   ```
   Script copy code (không gồm `.env`, chỉ copy các dòng `TELEGRAM_*` khi có `--env`) rồi chạy `setup_vps.sh`:
   ping Binance (dừng nếu bị chặn), tạo swap 1G, user `altscan`, venv, chạy test, cài systemd `altscan.service`
   ở chế độ **`--dry-run`**: chỉ ghi log, chưa gửi Telegram.
3. Xem log và thống kê sau khoảng 24h:
   ```bash
   ssh root@<IP> journalctl -u altscan -f
   ssh root@<IP> 'sudo -u altscan PYTHONPATH=/opt/altscan /opt/altscan/.venv/bin/python -m altscan.run --stats'
   ```
4. Bật gửi thật:
   ```bash
   ssh root@<IP> "echo 'ALTSCAN_ARGS=\"\"' > /etc/default/altscan && systemctl restart altscan"
   ```
5. Cập nhật code: chạy lại `deploy/altscan/push.sh root@<IP>` (giữ nguyên DB và chế độ).
6. Hết sóng: `scp root@<IP>:/opt/altscan/data/altscan/altscan.db .` rồi xoá VPS trên web nhà cung cấp.

Bot dùng khoảng 120 MB RAM, mỗi vòng 15–25 giây, khoảng 600 request. Weight tối đa 1800/2400 mỗi phút,
OI hist 300/1000 mỗi 5 phút.

## Giới hạn

- Ngưỡng chọn trên 30 ngày gần nhất (Binance chỉ giữ 30 ngày OI), universe là coin đang thanh khoản hôm nay
  (survivorship). Hiệu quả thật đo bằng tracker và báo cáo ngày. Nếu sau 1–2 tuần win% live < 15%, chạy lại
  `calibrate --refresh`.
- Điểm A (gom hàng) đứng riêng không có lợi thế trong giai đoạn hiệu chỉnh, nên chỉ hiện trong digest.
- Chỉ là bộ lọc để tự xem chart, không phải lời khuyên đầu tư.
