"""
Binance USD-M futures, signed REST (orders, positions, balance) for the altscan executor.

    c = BinanceUM(key, secret, demo=True)      # demo = Binance Futures Demo Trading (fake money)

Endpoints: market order POST /fapi/v1/order; TP/SL = conditional *algo* orders POST /fapi/v1/algoOrder
(Binance moved STOP_MARKET / TAKE_PROFIT_MARKET to the Algo service in Dec 2025, the old path answers -4120).
Keys come from the environment only (never logged). Use a key with Futures trading ON, withdrawals OFF,
and an IP whitelist.
"""

from __future__ import annotations

import hashlib
import hmac
import math
import time
from decimal import ROUND_DOWN, Decimal
from typing import Dict, List, Optional
from urllib.parse import urlencode

import requests

LIVE = "https://fapi.binance.com"
DEMO = "https://demo-fapi.binance.com"


class BinanceUMError(RuntimeError):
    def __init__(self, status: int, code, msg: str, path: str):
        super().__init__(f"{status} {path}: {code} {msg}")
        self.status, self.code, self.msg = status, code, msg


def _fmt(x: float, step: float) -> str:
    """Round DOWN to the exchange step and print without float noise."""
    d = Decimal(str(step))
    q = (Decimal(str(x)) / d).to_integral_value(rounding=ROUND_DOWN) * d
    return format(q.normalize(), "f")


def round_price(x: float, tick: float, up: bool = False) -> float:
    n = x / tick
    n = math.ceil(n - 1e-9) if up else math.floor(n + 1e-9)
    return float(_fmt(n * tick, tick))


class BinanceUM:
    def __init__(self, key: str, secret: str, demo: bool = True, session: Optional[requests.Session] = None,
                 timeout: float = 10.0, recv_window: int = 5000):
        if not key or not secret:
            raise ValueError("missing Binance API key/secret")
        self.base = DEMO if demo else LIVE
        self.demo = demo
        self._key, self._secret = key, secret.encode()
        self.s = session or requests.Session()
        self.s.trust_env = False
        self.timeout, self.recv = timeout, recv_window
        self._filters: Dict[str, dict] = {}

    # ------------------------------------------------------------------ core
    def _req(self, method: str, path: str, params: Optional[dict] = None, signed: bool = True):
        p = {k: v for k, v in (params or {}).items() if v is not None}
        headers = {"X-MBX-APIKEY": self._key}
        if signed:
            p["timestamp"] = int(time.time() * 1000)
            p["recvWindow"] = self.recv
            q = urlencode(p)
            q += "&signature=" + hmac.new(self._secret, q.encode(), hashlib.sha256).hexdigest()
        else:
            q = urlencode(p)
        url = f"{self.base}{path}?{q}" if q else self.base + path
        r = self.s.request(method, url, headers=headers, timeout=self.timeout)
        try:
            body = r.json()
        except ValueError:
            body = {"msg": r.text[:200]}
        if r.status_code != 200 or (isinstance(body, dict) and isinstance(body.get("code"), int) and body["code"] < 0):
            raise BinanceUMError(r.status_code, body.get("code") if isinstance(body, dict) else None,
                                 (body.get("msg") if isinstance(body, dict) else str(body))[:200], path)
        return body

    # ------------------------------------------------------------------ info
    def filters(self, symbol: str) -> dict:
        """{'step', 'min_qty', 'tick', 'min_notional'} from exchangeInfo (cached)."""
        if not self._filters:
            info = self._req("GET", "/fapi/v1/exchangeInfo", signed=False)
            for s in info.get("symbols", []):
                f = {x["filterType"]: x for x in s.get("filters", [])}
                lot = f.get("MARKET_LOT_SIZE") or f.get("LOT_SIZE") or {}
                self._filters[s["symbol"]] = {
                    "step": float(lot.get("stepSize") or f.get("LOT_SIZE", {}).get("stepSize") or 1),
                    "min_qty": float(lot.get("minQty") or 0),
                    "max_qty": float(lot.get("maxQty") or 0) or float("inf"),
                    "tick": float(f.get("PRICE_FILTER", {}).get("tickSize") or 1e-8),
                    "min_notional": float(f.get("MIN_NOTIONAL", {}).get("notional") or 5),
                }
        return self._filters[symbol]

    def hedge_mode(self) -> bool:
        return bool(self._req("GET", "/fapi/v1/positionSide/dual").get("dualSidePosition"))

    def equity_usdt(self) -> float:
        """Wallet balance + unrealized PnL of the USDT asset."""
        for a in self._req("GET", "/fapi/v2/balance"):
            if a.get("asset") == "USDT":
                return float(a.get("balance", 0)) + float(a.get("crossUnPnl", 0) or 0)
        return 0.0

    def available_usdt(self) -> float:
        for a in self._req("GET", "/fapi/v2/balance"):
            if a.get("asset") == "USDT":
                return float(a.get("availableBalance", 0))
        return 0.0

    def positions(self) -> Dict[str, dict]:
        """symbol → {'amt' (signed), 'entry', 'upnl', 'mark'} for non-zero positions."""
        out = {}
        for p in self._req("GET", "/fapi/v3/positionRisk"):
            amt = float(p.get("positionAmt", 0))
            if amt:
                out[p["symbol"]] = {"amt": amt, "entry": float(p.get("entryPrice", 0)),
                                    "upnl": float(p.get("unRealizedProfit", 0)), "mark": float(p.get("markPrice", 0))}
        return out

    # ------------------------------------------------------------------ setup
    def set_leverage(self, symbol: str, lev: int) -> None:
        self._req("POST", "/fapi/v1/leverage", {"symbol": symbol, "leverage": int(lev)})

    def _margin_type(self, symbol: str, kind: str) -> None:
        try:
            self._req("POST", "/fapi/v1/marginType", {"symbol": symbol, "marginType": kind})
        except BinanceUMError as e:
            if e.code != -4046:                    # "No need to change margin type."
                raise

    def set_isolated(self, symbol: str) -> None:
        self._margin_type(symbol, "ISOLATED")

    def set_cross(self, symbol: str) -> None:
        self._margin_type(symbol, "CROSSED")

    # ------------------------------------------------------------------ orders
    def market(self, symbol: str, side: str, qty: float, reduce_only: bool = False,
               client_id: Optional[str] = None) -> dict:
        f = self.filters(symbol)
        return self._req("POST", "/fapi/v1/order", {
            "symbol": symbol, "side": side, "type": "MARKET", "quantity": _fmt(qty, f["step"]),
            "reduceOnly": "true" if reduce_only else None, "newClientOrderId": client_id,
            "newOrderRespType": "RESULT"})

    def close_order(self, symbol: str, kind: str, side: str, trigger: float, client_id: Optional[str] = None) -> dict:
        """kind 'SL' → STOP_MARKET, 'TP' → TAKE_PROFIT_MARKET; closes the whole position, mark-price trigger."""
        f = self.filters(symbol)
        return self._req("POST", "/fapi/v1/algoOrder", {
            "algoType": "CONDITIONAL", "symbol": symbol, "side": side,
            "type": "STOP_MARKET" if kind == "SL" else "TAKE_PROFIT_MARKET",
            "triggerPrice": _fmt(trigger, f["tick"]), "closePosition": "true", "workingType": "MARK_PRICE",
            "priceProtect": "true", "clientAlgoId": client_id})

    def cancel_close_orders(self, symbol: str) -> None:
        self._req("DELETE", "/fapi/v1/algoOpenOrders", {"symbol": symbol})

    def closed_pnl(self, symbol: str, since_ms: int) -> Optional[dict]:
        """Realized PnL + commissions + funding on this coin since `since_ms` (None until a close is booked)."""
        rows = self._req("GET", "/fapi/v1/income", {"symbol": symbol, "startTime": int(since_ms), "limit": 1000})
        if not any(r.get("incomeType") == "REALIZED_PNL" for r in rows):
            return None
        keep = ("REALIZED_PNL", "COMMISSION", "FUNDING_FEE")
        return {"pnl": sum(float(r.get("income") or 0) for r in rows if r.get("incomeType") in keep), "exit": None}

    def open_close_orders(self, symbol: Optional[str] = None) -> List[dict]:
        r = self._req("GET", "/fapi/v1/openAlgoOrders", {"symbol": symbol})
        return r if isinstance(r, list) else r.get("orders", [])
