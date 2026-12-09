"""
Cost/safety watchdog, run once per scan cycle:

- Outbound traffic this month (Linux /sys counters, survives reboots via the DB). The bot
  sends ~1 GB/month; crossing 50/200/500 GB means the box is doing something else
  (compromised) → Telegram alert to destroy it before bandwidth overage is billed.
- Lifetime reminder: the VPS is meant to live ~60 days. Reminds 5 days before, on the
  day, then every 3 days, to download the DB and *Destroy* (Stop is still billed).
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import pandas as pd

from altscan.store import Store
from botdown.swing_common import h

GB = 1024 ** 3


def net_tx_bytes(sys_net: Path = Path("/sys/class/net")) -> Optional[int]:
    """Total bytes sent by all non-loopback interfaces since boot (None if not Linux)."""
    if not sys_net.is_dir():
        return None
    total = 0
    for iface in sys_net.iterdir():
        if iface.name == "lo":
            continue
        f = iface / "statistics" / "tx_bytes"
        try:
            total += int(f.read_text().strip())
        except (OSError, ValueError):
            continue
    return total


def accumulate_tx(month: str, counter: int, prev_month: Optional[str], prev_counter: Optional[int],
                  prev_total: int) -> int:
    """Month-to-date bytes. Counter resets on reboot (counter < prev) → count it from zero."""
    if prev_counter is None:
        delta = 0  # first sight: no baseline yet
    elif counter >= prev_counter:
        delta = counter - prev_counter
    else:
        delta = counter
    total = prev_total if prev_month == month else 0
    return total + delta


def crossed(total_gb: float, levels: Sequence[float], already: Sequence[float]) -> List[float]:
    return [lv for lv in levels if total_gb >= lv and lv not in already]


def lifetime_due(days: float, lifetime: int, last_day: Optional[int]) -> Optional[int]:
    """Day number to remind on (lifetime-5, lifetime, then every 3 days), or None."""
    d = int(days)
    if d < lifetime - 5:
        return None
    if d < lifetime:
        target = lifetime - 5
    else:
        target = lifetime + ((d - lifetime) // 3) * 3
    return target if last_day is None or last_day < target else None


def check(store: Store, cfg, now: pd.Timestamp) -> List[str]:
    """Return Telegram messages to send (state kept in the meta table)."""
    msgs: List[str] = []

    first = store.get("first_run")
    if first is None:
        store.set("first_run", now.isoformat())
        first = now.isoformat()
    days = (now - pd.Timestamp(first)).total_seconds() / 86400
    last = store.get("lifetime_reminded_day")
    due = lifetime_due(days, cfg.lifetime_days, int(last) if last else None)
    if due is not None:
        store.set("lifetime_reminded_day", str(due))
        msgs.append(
            f"⏰ <b>altscan</b> đã chạy {int(days)} ngày (kế hoạch {cfg.lifetime_days} ngày).\n"
            "Khi xong sóng: tải DB về Mac\n"
            "<code>scp root@IP:/opt/altscan/data/altscan/altscan.db .</code>\n"
            "rồi vào Vultr → server → <b>Destroy</b>. Stop vẫn bị tính tiền.")

    counter = net_tx_bytes()
    if counter is not None:
        month = now.strftime("%Y-%m")
        pm, pc, pt = store.get("tx_month"), store.get("tx_counter"), store.get("tx_total")
        total = accumulate_tx(month, counter, pm, int(pc) if pc else None, int(pt) if pt and pm == month else 0)
        store.set("tx_month", month)
        store.set("tx_counter", str(counter))
        store.set("tx_total", str(total))
        sent_key = f"tx_alerted_{month}"
        already = [float(x) for x in (store.get(sent_key) or "").split(",") if x]
        new = crossed(total / GB, cfg.tx_alert_gb, already)
        if new:
            store.set(sent_key, ",".join(str(x) for x in already + new))
            msgs.append(
                f"🚨 <b>altscan VPS</b> đã gửi ra <b>{total / GB:.0f} GB</b> trong tháng {h(month)} "
                f"(bot bình thường chỉ khoảng 1 GB).\n"
                "Có thể máy đã bị chiếm. Vào Vultr <b>Destroy</b> server ngay, đổi mật khẩu Vultr, "
                "kiểm tra 2FA, rồi tạo máy mới và chạy lại push.sh.")
    return msgs


def tx_summary(store: Store) -> Tuple[Optional[str], float]:
    t = store.get("tx_total")
    return store.get("tx_month"), (int(t) / GB if t else 0.0)
