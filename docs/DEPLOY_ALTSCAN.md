# Altscan — quét 300 altcoin → Telegram

Bot quét top ~300 coin perp USDT-M trên Binance Futures, 15 phút một lần, chấm 3 điểm và bắn tín hiệu về Telegram.
Dự kiến chạy khoảng 2 tháng trong sóng altcoin, xong thì xoá VPS.

| Điểm | Ý nghĩa | Thành phần |
| --- | --- | --- |
| **A** Gom hàng sớm | giá nén, OI tăng khi giá đi ngang | BB 4h hẹp, OI 24h ↑, volume 24h ↑, funding ≤ 0, biên độ 7d hẹp |
| **B** Breakout | phá đỉnh có volume | đóng trên đỉnh 72h/7d, volume 1h ×, OI 4h ↑, nến đóng gần đỉnh |
| **C** Mạnh vs BTC | dẫn dắt | hạng RS vs BTC 24h/3d/7d, EMA20>50 4h, RSI 4h 55–75 |
| **X** Tổng hợp | | 0.5·max(A,B) + 0.2·min(A,B) + 0.3·C − phạt (funding nóng, đã chạy +30%, RSI>80) |

**Universe:** mọi coin perp USDT-M đang giao dịch (khoảng 513, đã bỏ BTC/ETH/stable/vàng và coin mới dưới 14 ngày).
Nhóm **chính** = top 300 có volume ≥ $2M/24h: có HOT, trigger 15m (shadow). Nhóm **coin nhỏ** = phần còn lại: được chấm
điểm, xếp hạng RS so với nhóm chính, hiện ở mục 🧊 trong digest. Hiệu chỉnh 30 ngày cho thấy nhóm này không có quy tắc
HOT nào có EV dương (nền chỉ 2.8%), nên `small_hot_breakout` / `small_hot_combo` = None (chỉ digest).

**⏱ Trigger nến 15m (điểm F):** mỗi vòng chạy 10 giây sau khi nến 15m đóng. F = nến 15m đóng trên đỉnh 72h/24h,
volume 15m gấp nhiều lần, OI 1h tăng, nến đóng gần đỉnh; chỉ báo khi nến 1h đã đóng gần nhất có X hoặc C đủ cao
(bối cảnh). Ngưỡng trong `altscan/config.py` (`hot_fast`, `fast_ctx_x`, `fast_ctx_c`), hiệu chỉnh bằng
`python -m altscan.calibrate_fast` → [ALTSCAN_CALIBRATION_15M.md](ALTSCAN_CALIBRATION_15M.md).

**Kết quả nghiên cứu 6 tháng (06→12/2026, [ALTSCAN_RESEARCH.md](ALTSCAN_RESEARCH.md)):** HOT long **âm ngoài mẫu**
(≈ −1%/lệnh sau phí, tệ hơn vào ngẫu nhiên); tháng 11 dương chủ yếu vì ngưỡng được chọn trên chính tháng đó. Tin HOT
giờ ghi rõ "chỉ để theo dõi". Chiến lược duy nhất dương ổn định ngoài mẫu là **R – đảo chiều**: short coin vừa HOT khi
thị trường alt yếu (trung vị 7d nhóm chính < 0), TP 10% / SL 5% / tối đa 24h → +0.56%/lệnh (CI90 +0.28…+0.85%),
dương mọi tháng ngoài mẫu nhưng hơi âm 07/11→06/12. Bot chạy R ở **shadow** (`fade_mode`): ghi DB, tracker chấm theo
short TP10/SL5/24h, hiện ở báo cáo ngày (🧪), digest có dòng trạng thái thị trường alt. Chuyển `fade_mode="alert"` chỉ
khi tracker live xác nhận (≥ 50 lệnh, TB > 0).

**Từ 08/12/2026 (theo [ALTSCAN_FILTERS.md](ALTSCAN_FILTERS.md), user duyệt):** R gửi tin thật (`fade_mode="alert"`) nhưng chỉ khi thêm L/S tài khoản ≥ 2 và OI ≥ $2M, TP 4 ATR / SL 2 ATR (4h) / 48h. Long HOT chỉ gửi khi OI/vốn hoá ≥ 0.2 hoặc top trader L/S TK ≤ 1 (còn lại ghi shadow `L`). Mỗi tin có vào / TP / SL / giữ tối đa / R:R; tracker chấm đúng mức đó. Backup DB trước deploy: `/root/altscan.db.bak-20261208`.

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
   Có nhiều SSH key trên Mac thì chỉ định key: `ALTSCAN_SSH_KEY=~/.ssh/<key> deploy/altscan/push.sh root@<IP> --env`.
   Script copy code (không gồm `.env`, chỉ copy các dòng `TELEGRAM_*` khi có `--env`) rồi chạy `setup_vps.sh`:
   ping Binance (dừng nếu bị chặn), khoá bảo mật máy (`harden_vps.sh`), tạo swap 1G, user `altscan`, venv, chạy test, cài systemd `altscan.service`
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

## Swing 1D/1W BTC/ETH trên cùng VPS

`botdown/run_swing_signals.py --heartbeat` chạy bằng `swing-crypto.timer` lúc 07:10 VN (user `altscan`, sandbox, chỉ ghi `data/`).
Chế độ ở `/etc/default/swing-crypto` (`SWING_ARGS="--dry-run"` để thử). Log: `journalctl -u swing-crypto`.
Chạy tay: `systemctl start swing-crypto`. Lịch: `systemctl list-timers swing-crypto.timer`.
File chống gửi trùng `data/swing/swing_sent.json` đã chuyển từ Mac; job launchd trên Mac đang disabled.

## An toàn chi phí và bảo mật

Vultr không cho tự đặt trần chi tiêu hằng tháng. Riêng con bot thì tối đa bằng giá gói (~$6/tháng). Hoá đơn chỉ to
nếu tài khoản hoặc máy bị chiếm, hoặc tự bật thêm dịch vụ.

**Tự động (script làm sẵn):**

| Biện pháp | Ở đâu |
| --- | --- |
| SSH chỉ cho đăng nhập bằng key, tắt mật khẩu (chỉ bật khi root đã có key, tránh tự khoá mình) | `deploy/altscan/harden_vps.sh` |
| Firewall ufw: chặn mọi kết nối vào, chỉ mở 22/tcp có giới hạn tốc độ | `harden_vps.sh` |
| fail2ban chặn IP dò mật khẩu SSH | `harden_vps.sh` |
| Tự cài bản vá bảo mật, tự reboot 02:30 VN khi cần (bot tự chạy lại) | `harden_vps.sh` |
| Log tối đa 200 MB, không thể làm đầy ổ đĩa | `harden_vps.sh` |
| Service chạy bằng user riêng, sandbox systemd (chỉ ghi được `data/`), RAM tối đa 600 MB | `deploy/altscan/altscan.service` |
| Báo Telegram khi VPS gửi ra quá 50 / 200 / 500 GB trong tháng (bot chỉ dùng ~1 GB, vượt mức là dấu hiệu máy bị chiếm) | `altscan/watchdog.py` |
| Nhắc tải DB rồi **Destroy** VPS vào ngày 55, 60, sau đó cứ 3 ngày một lần | `altscan/watchdog.py` (`lifetime_days`) |
| `--stats` hiện lưu lượng gửi ra trong tháng | `altscan/run.py` |

Ở chế độ `--dry-run`, cảnh báo watchdog chỉ in vào log. Bật gửi thật thì cảnh báo mới về Telegram.

**Việc bạn tự làm trên tài khoản (bot không làm thay được):**

- [ ] Vultr → Account → Authentication: bật **2FA**, dùng mật khẩu riêng, mạnh.
- [ ] **Trần cứng ở phía thẻ:** dùng thẻ ảo hoặc thẻ phụ và đặt hạn mức giao dịch online quốc tế trong app ngân hàng
      (ví dụ 300–500k VND/tháng). Hoặc không lưu thẻ mà nạp trước qua PayPal: hết tiền thì máy bị tạm dừng, không bị trừ thêm.
- [ ] Không tạo **API key** Vultr (Account → API để tắt). Khoá này có toàn quyền tạo máy.
- [ ] Khi tạo VPS: **tắt Auto Backups**, không tạo Snapshot, không thêm Block Storage hay IP phụ.
- [ ] Mỗi tuần mở Billing xem *pending charges*, nên khoảng $1.5/tuần.
- [ ] Hết sóng: **Destroy**, không phải Stop.

## Giới hạn

- Ngưỡng chọn trên 30 ngày gần nhất (Binance chỉ giữ 30 ngày OI), universe là coin đang thanh khoản hôm nay
  (survivorship). Hiệu quả thật đo bằng tracker và báo cáo ngày. Nếu sau 1–2 tuần win% live < 15%, chạy lại
  `calibrate --refresh`.
- Điểm A (gom hàng) đứng riêng không có lợi thế trong giai đoạn hiệu chỉnh, nên chỉ hiện trong digest.
- Chỉ là bộ lọc để tự xem chart, không phải lời khuyên đầu tư.
