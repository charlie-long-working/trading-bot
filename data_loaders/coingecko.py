"""
Market cap / circulating supply from the free CoinGecko API (no key), matched to Binance futures symbols.

    markets = fetch_markets(pages=6)              # top 1500 coins by market cap, ~6 requests
    caps = match_binance(markets, {"PEPEUSDT"...: price})  # symbol → CoinMatch

Matching: Binance base minus the 1000/1000000 multiplier prefix ("1000PEPE" → PEPE, ×1000), then the
CoinGecko coin with that ticker whose price is closest to Binance price / multiplier (within 35%).
Coins with no match get no market cap (callers decide whether that passes a filter).
Free tier: ~5–15 calls/min, so 429 → wait and retry; refresh at most every few hours.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Dict, List, Optional

import requests

URL = "https://api.coingecko.com/api/v3/coins/markets"
# Binance bases whose CoinGecko ticker differs (base → coingecko symbol)
ALIASES = {"BEAMX": "beam", "LUNA2": "luna", "RONIN": "ron", "BTCDOM": "", "DEFI": ""}


@dataclass
class CoinMatch:
    symbol: str          # Binance symbol
    cg_id: str
    mcap: float          # USD, CoinGecko market_cap
    circ_supply: float   # coins (not the 1000× contract unit)
    mult: float          # Binance contract unit multiplier (1000PEPE → 1000)


def fetch_markets(pages: int = 6, per_page: int = 250, session: Optional[requests.Session] = None,
                  retries: int = 5) -> List[dict]:
    s = session or requests.Session()
    s.trust_env = False
    out: List[dict] = []
    for page in range(1, pages + 1):
        for attempt in range(retries):
            r = s.get(URL, params={"vs_currency": "usd", "order": "market_cap_desc",
                                   "per_page": per_page, "page": page}, timeout=30)
            if r.status_code == 200:
                out += r.json()
                break
            if r.status_code == 429:
                time.sleep(20 * (attempt + 1))
                continue
            r.raise_for_status()
        else:
            raise RuntimeError(f"coingecko page {page}: rate limited")
        time.sleep(2.5)
    return out


def split_base(symbol: str) -> tuple:
    """'1000PEPEUSDT' → ('pepe', 1000.0); 'ARBUSDT' → ('arb', 1.0)."""
    base = symbol[:-4] if symbol.endswith("USDT") else symbol
    m = re.fullmatch(r"(1000000|100000|10000|1000|1M)([A-Z0-9]+)", base)
    mult = 1.0
    if m:
        pre, rest = m.groups()
        mult = 1e6 if pre in ("1000000", "1M") else float(pre)
        base = rest
    if base in ALIASES:
        return ALIASES[base], mult
    return base.lower(), mult


def match_binance(markets: List[dict], prices: Dict[str, float], tol: float = 0.35) -> Dict[str, CoinMatch]:
    by_sym: Dict[str, List[dict]] = {}
    for m in markets:
        if m.get("market_cap"):
            by_sym.setdefault(str(m.get("symbol", "")).lower(), []).append(m)
    out: Dict[str, CoinMatch] = {}
    for sym, px in prices.items():
        tick, mult = split_base(sym)
        cands = by_sym.get(tick) if tick else None
        if not cands or not px:
            continue
        unit = px / mult
        best, err = None, tol
        for c in cands:
            cp = c.get("current_price") or 0
            if cp <= 0:
                continue
            e = abs(unit / cp - 1)
            if e < err:
                best, err = c, e
        if best is None:
            continue
        supply = float(best.get("circulating_supply") or 0) or float(best["market_cap"]) / float(best["current_price"])
        out[sym] = CoinMatch(sym, best["id"], float(best["market_cap"]), supply, mult)
    return out
