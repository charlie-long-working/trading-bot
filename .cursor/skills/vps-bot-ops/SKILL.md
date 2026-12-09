---
name: vps-bot-ops
description: >-
  Vận hành bot trading trên VPS Vultr Singapore (altscan + swing-crypto, systemd) và tin
  Telegram của nó: xem trạng thái/log, deploy code mới, bật/tắt dry-run, gửi tin thử,
  sửa lỗi bot không báo Telegram, watchdog băng thông/hạn VPS. Dùng khi user nói VPS, Vultr,
  server, systemd, journalctl, "bot không báo", "deploy", "push lên VPS", tg-notify.
  Sửa logic/code bot → skill trading-bot.
---

# VPS bot ops (Vultr → Telegram)

Code: `Documents/Cursor/Trading-bot` (chi tiết code → skill `trading-bot`, deploy đầy đủ → `docs/DEPLOY_ALTSCAN.md`).
Script Telegram cấp máy: `Documents/Cursor/vultr-telegram-notify/scripts/` (`tg-notify.sh`, `tg-lib.sh`).

## Bản đồ

| Thứ | Ở đâu trên VPS |
|-----|----------------|
| Code + venv | `/opt/altscan` (`.venv/bin/python`, `PYTHONPATH=/opt/altscan`) |
| Secrets | `/opt/altscan/.env`: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `ALTSCAN_TELEGRAM_CHAT_ID`, `ALTSCAN_TRADE=okx-demo`, `OKX_DEMO_*` (altscan); Fund B okx-demo cần thêm `FUND_B_OKX_DEMO_*` (sub-account riêng, chưa có). Chỉ `grep -c`/`grep "^ALTSCAN_TRADE"`, không in giá trị khoá |
| Scanner 15' | `altscan.service` (Restart=always), chế độ ở `/etc/default/altscan` → `ALTSCAN_ARGS` (hiện `""` = gửi thật) |
| Swing 1D/1W | `swing-crypto.timer` 07:10 VN → `swing-crypto.service`, chế độ `/etc/default/swing-crypto` → `SWING_ARGS` |
| Quỹ B | `fund-b.timer` 07:15 VN → `fund-b.service` (oneshot), chế độ `/etc/default/fund-b` → `FUND_B_ARGS` (hiện `--commit --send` = paper); sổ `/opt/altscan/data/fund_b/fund_b.db` |
| DB / dedupe | `/opt/altscan/data/altscan/altscan.db`, `/opt/altscan/data/swing/swing_sent.json` |

Trạng thái live, việc đang chờ user và lý do từng lựa chọn: bảng "Đang chạy thật trên VPS" trong skill `trading-bot`.
| Tin cấp máy (deploy, reboot…) | `tg-notify.sh` đọc `~/.vultr-telegram/config` |

Tin bot đi qua **một** client: `notify/telegram.py` (HTML, phải `html.escape` text động). Không viết client Telegram thứ hai trong Python; script shell `tg-notify.sh` chỉ dùng cho tin vận hành.

## Host

Không ghi IP vào repo (repo public). Đọc host theo thứ tự: biến `VPS_HOST` → file `~/.config/vps-bot/host` (một dòng `root@<IP>`) → hỏi user rồi đề nghị lưu vào file đó. Nhiều SSH key thì `ALTSCAN_SSH_KEY=~/.ssh/<key>`.

```bash
H=${VPS_HOST:-$(cat ~/.config/vps-bot/host)}
SSH="ssh ${ALTSCAN_SSH_KEY:+-i $ALTSCAN_SSH_KEY -o IdentitiesOnly=yes} $H"
```

SSH chỉ chạy từ Mac của user (Remote Control / terminal), không chạy được từ cloud container.

## Việc thường gặp

**Trạng thái nhanh** (chỉ đọc, làm ngay không cần hỏi):
```bash
$SSH 'systemctl is-active altscan; systemctl list-timers swing-crypto.timer fund-b.timer --no-pager;
      cat /etc/default/altscan /etc/default/swing-crypto /etc/default/fund-b 2>/dev/null; grep "^ALTSCAN_TRADE" /opt/altscan/.env;
      uptime; free -m | head -2; df -h / | tail -1'
$SSH 'journalctl -u altscan --since "2 hours ago" --no-pager | grep -v systemd | tail -60'   # "cycle ok", "trade:", "season"
$SSH 'journalctl -u swing-crypto -n 80 --no-pager; journalctl -u fund-b -n 40 --no-pager'
$SSH 'sudo -u altscan PYTHONPATH=/opt/altscan /opt/altscan/.venv/bin/python -m altscan.run --stats'
$SSH 'cd /opt/altscan && sudo -u altscan PYTHONPATH=. .venv/bin/python -m altscan.fund_b --status'   # NAV Quỹ B
```
Đếm lỗi: đừng `grep -i error` (mọi dòng "0 errors" đều khớp) — dùng `grep -E "Traceback|ERROR|SEND FAIL"`.
Chạy thử Quỹ B không ghi sổ/không gửi: `python -m altscan.fund_b` (thêm `--mode okx-demo` để xem lệnh sẽ đặt).

**Deploy code mới** (từ `Trading-bot/` trên Mac; giữ DB và chế độ):
```bash
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -t .   # xanh rồi mới push
deploy/altscan/push.sh "$H"          # thêm --env khi đổi token/chat Telegram
$SSH 'systemctl is-active altscan && journalctl -u altscan -n 30 --no-pager'
```
`setup_vps.sh` chạy test trên VPS và dừng nếu Binance bị chặn (451). Sau deploy có thể báo: `tg-notify.sh "✅ altscan deploy $(git rev-parse --short HEAD)"`.

**Dry-run ↔ gửi thật** (đổi sang gửi thật = tin ra ngoài → chỉ làm khi user bảo rõ):
```bash
$SSH "echo 'ALTSCAN_ARGS=\"--dry-run\"' > /etc/default/altscan && systemctl restart altscan"   # tắt gửi
$SSH "echo 'ALTSCAN_ARGS=\"\"' > /etc/default/altscan && systemctl restart altscan"            # bật gửi
$SSH "echo 'SWING_ARGS=\"--dry-run\"' > /etc/default/swing-crypto"                           # swing thử
$SSH 'systemctl start swing-crypto && journalctl -u swing-crypto -n 40 --no-pager'           # chạy swing tay
```

**Thử Telegram**: trên Mac luôn `--dry-run` trước (rule repo). Kiểm tra token/chat trên VPS mà không in token:
```bash
$SSH 'cd /opt/altscan && sudo -u altscan PYTHONPATH=. .venv/bin/python -c "from notify.telegram import send_message as s; print(s(\"🔧 test từ VPS\"))"'
```
Tin này gửi thật → hỏi user trước.

**Cài tg-notify lên VPS** (một lần): `scp` hai script vào `/usr/local/bin/`, cần `curl jq`; tạo `~/.vultr-telegram/config` (chmod 600) với `TELEGRAM_BOT_TOKEN=`/`TELEGRAM_CHAT_ID=` lấy từ `/opt/altscan/.env` bằng `grep` trên VPS, không copy token qua chat. Dùng: `tg-notify.sh "<text>" HTML`.

## Bot không báo Telegram — dò theo thứ tự

1. `systemctl is-active altscan` / `systemctl status swing-crypto` — chết hay đang restart loop (`journalctl -u altscan -p err`).
2. `/etc/default/altscan` còn `--dry-run`? Watchdog cũng chỉ in log khi dry-run.
3. Log có `SEND FAIL` / `Telegram API: 400` → thường là HTML chưa escape (`<` thô), hoặc `chat not found` / `401` → sai `.env` (push lại với `--env`).
4. Log có `451` / timeout Binance → VPS phải ở Singapore; không dời sang region Mỹ.
5. Không có lỗi mà vẫn im → có thể không có tín hiệu (HOT cooldown 6h, swing chỉ báo khi kịch bản vừa bật). Xem `--stats` và digest 4h/báo cáo 08:00 VN.
6. Swing: `systemctl list-timers` có lịch? dedupe `swing_sent.json` đã chặn tin trùng?

## Ranh giới an toàn

- Chỉ đọc (status, log, stats): làm luôn. Restart / deploy khi user yêu cầu. Bật gửi thật, gửi tin thử, xoá DB, `--no-dedupe`, Destroy VPS: chỉ khi user nói rõ.
- Không in/commit `TELEGRAM_BOT_TOKEN`, IP VPS hay `.env` (repo public). Không mở thêm port ngoài 22 (ufw do `harden_vps.sh` quản).
- Hết sóng (watchdog nhắc ngày 55/60): `scp "$H":/opt/altscan/data/altscan/altscan.db .` rồi user tự **Destroy** trên web Vultr.
- Đổi file systemd/`setup_vps.sh`: sửa trong `deploy/altscan/`, push lại; cập nhật `docs/DEPLOY_ALTSCAN.md` và bảng trên.
