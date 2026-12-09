"""Pick the scan universe: top-N USDT-M coin perpetuals by 24h quote volume."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from altscan.config import CFG, EXCLUDE_BASES, GENERIC_SECTORS, Config


@dataclass
class Coin:
    symbol: str
    base: str
    sectors: List[str] = field(default_factory=list)
    quote_volume: float = 0.0
    onboard_ms: int = 0
    tier: str = "main"          # main = top_n with ≥ min_quote_vol; small = the rest


def build_universe(exchange_info: dict, tickers: List[dict], cfg: Config = CFG,
                   now_ms: Optional[int] = None) -> List[Coin]:
    """
    Keep COIN-type PERPETUAL USDT contracts that are TRADING, older than `min_age_days`,
    not BTC/ETH/stables. Tier "main" = top `top_n` with 24h quote volume ≥ `min_quote_vol`;
    with `small_tier`, every other coin (≥ `small_min_quote_vol`) is returned as tier "small".
    Excludes TradFi perps (stocks, commodities, FX), index contracts and quarterlies.
    """
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    min_onboard = now_ms - cfg.min_age_days * 86_400_000
    vol: Dict[str, float] = {t["symbol"]: float(t.get("quoteVolume") or 0) for t in tickers}
    coins: List[Coin] = []
    for s in exchange_info.get("symbols", []):
        if (s.get("contractType") != "PERPETUAL" or s.get("status") != "TRADING"
                or s.get("quoteAsset") != "USDT" or s.get("underlyingType", "COIN") != "COIN"):
            continue
        base = s.get("baseAsset", "")
        if base in EXCLUDE_BASES or base.lstrip("0123456789") in EXCLUDE_BASES:
            continue
        if int(s.get("onboardDate") or 0) > min_onboard:
            continue
        qv = vol.get(s["symbol"], 0.0)
        if qv < (cfg.small_min_quote_vol if cfg.small_tier else cfg.min_quote_vol):
            continue
        sectors = [t for t in (s.get("underlyingSubType") or []) if t not in GENERIC_SECTORS]
        coins.append(Coin(s["symbol"], base, sectors, qv, int(s.get("onboardDate") or 0)))
    coins.sort(key=lambda c: -c.quote_volume)
    main = [c for c in coins if c.quote_volume >= cfg.min_quote_vol][: cfg.top_n]
    if not cfg.small_tier:
        return main
    main_set = {c.symbol for c in main}
    small = [c for c in coins if c.symbol not in main_set]
    for c in small:
        c.tier = "small"
    return main + small


def funding_map(premium_index: List[dict]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for p in premium_index:
        try:
            out[p["symbol"]] = float(p.get("lastFundingRate") or 0.0)
        except (TypeError, ValueError):
            continue
    return out
