"""
OKX USDT perpetual swaps for the altscan executor, with the same interface as exchange.binance_um.BinanceUM
so altscan.executor can trade on either venue. Signals stay on Binance data; quantities and prices are given
and returned in *Binance* units (e.g. 1000PEPEUSDT = 1000 PEPE per unit) and converted here with OKX ctVal.

    c = OKXSwap(key, secret, passphrase, demo=True)   # demo = OKX Demo Trading (header x-simulated-trading: 1)

Orders: market entry with tdMode isolated; SL and TP as separate reduce-only conditional algo orders
(trigger on mark price, market fill). Requires the account in one-way ("net_mode") position mode.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional
from urllib.parse import urlencode

import requests

from exchange.binance_um import BinanceUMError, _fmt

BASE = "https://www.okx.com"


def binance_to_okx(symbol: str) -> tuple:
    """'1000PEPEUSDT' → ('PEPE-USDT-SWAP', 1000.0); 'ONEUSDT' → ('ONE-USDT-SWAP', 1.0)."""
    base = symbol[:-4] if symbol.endswith("USDT") else symbol
    m = re.fullmatch(r"(1000000|1000|1M)([A-Z0-9]+)", base)
    mult = 1.0
    if m:
        pre, base = m.groups()
        mult = 1e6 if pre in ("1000000", "1M") else 1000.0
    return f"{base}-USDT-SWAP", mult


class OKXSwap:
    def __init__(self, key: str, secret: str, passphrase: str, demo: bool = True,
                 session: Optional[requests.Session] = None, timeout: float = 10.0):
        if not key or not secret or not passphrase:
            raise ValueError("missing OKX API key/secret/passphrase")
        self.demo = demo
        self.venue = "okx"
        self._key, self._secret, self._pass = key, secret.encode(), passphrase
        self.s = session or requests.Session()
        self.s.trust_env = False
        self.timeout = timeout
        self._inst: Dict[str, dict] = {}

    # ------------------------------------------------------------------ core
    def _req(self, method: str, path: str, params: Optional[dict] = None, body=None, signed: bool = True):
        q = "?" + urlencode({k: v for k, v in (params or {}).items() if v is not None}) if params else ""
        b = json.dumps(body) if body is not None else ""
        headers = {"Content-Type": "application/json"}
        if signed:
            ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(time.time() * 1000) % 1000:03d}Z"
            pre = ts + method + path + q + b
            headers.update({
                "OK-ACCESS-KEY": self._key,
                "OK-ACCESS-SIGN": base64.b64encode(hmac.new(self._secret, pre.encode(), hashlib.sha256).digest()).decode(),
                "OK-ACCESS-TIMESTAMP": ts, "OK-ACCESS-PASSPHRASE": self._pass})
        if self.demo:
            headers["x-simulated-trading"] = "1"
        r = self.s.request(method, BASE + path + q, data=b or None, headers=headers, timeout=self.timeout)
        try:
            j = r.json()
        except ValueError:
            j = {"code": str(r.status_code), "msg": r.text[:200]}
        code = str(j.get("code", ""))
        if r.status_code != 200 or code not in ("0", ""):
            msg = j.get("msg") or ""
            data = j.get("data") or []
            if data and isinstance(data, list) and isinstance(data[0], dict) and data[0].get("sMsg"):
                msg = f"{msg} {data[0].get('sCode')} {data[0]['sMsg']}".strip()
            raise BinanceUMError(r.status_code, code, msg[:200], path)
        return j.get("data", [])

    # ------------------------------------------------------------------ instruments
    def _load(self) -> None:
        if not self._inst:
            for i in self._req("GET", "/api/v5/public/instruments", {"instType": "SWAP"}, signed=False):
                if i.get("settleCcy") == "USDT" and i.get("state") == "live":
                    self._inst[i["instId"]] = i

    def supports(self, symbol: str) -> bool:
        self._load()
        return binance_to_okx(symbol)[0] in self._inst

    def _info(self, symbol: str):
        self._load()
        inst, mult = binance_to_okx(symbol)
        if inst not in self._inst:
            raise BinanceUMError(400, "nosym", f"{symbol} không có trên OKX", "/api/v5/public/instruments")
        return inst, mult, self._inst[inst]

    def filters(self, symbol: str) -> dict:
        """In Binance units: step/min_qty in contracts×ctVal/mult, tick in OKX tick × mult."""
        inst, mult, i = self._info(symbol)
        ct = float(i["ctVal"])
        return {"step": float(i["lotSz"]) * ct / mult, "min_qty": float(i["minSz"]) * ct / mult,
                "max_qty": float(i.get("maxMktSz") or 1e12) * ct / mult, "tick": float(i["tickSz"]) * mult,
                "min_notional": 0.0}

    def _contracts(self, symbol: str, qty: float) -> str:
        inst, mult, i = self._info(symbol)
        return _fmt(qty * mult / float(i["ctVal"]), float(i["lotSz"]))

    # ------------------------------------------------------------------ account
    def hedge_mode(self) -> bool:
        return self._req("GET", "/api/v5/account/config")[0].get("posMode") != "net_mode"

    def _usdt(self) -> dict:
        d = self._req("GET", "/api/v5/account/balance", {"ccy": "USDT"})
        for x in (d[0].get("details") if d else []) or []:
            if x.get("ccy") == "USDT":
                return x
        return {}

    def equity_usdt(self) -> float:
        return float(self._usdt().get("eq") or 0)

    def available_usdt(self) -> float:
        u = self._usdt()
        return float(u.get("availEq") or u.get("availBal") or 0)

    def _bsym(self, inst: str) -> tuple:
        """OKX instId → (Binance symbol, mult), using Binance's own naming (PEPE is 1000PEPEUSDT there)."""
        if not hasattr(self, "_bmap"):
            self._bmap: Dict[str, tuple] = {}
            try:
                r = self.s.get("https://fapi.binance.com/fapi/v1/exchangeInfo", timeout=self.timeout).json()
                for x in r.get("symbols", []):
                    if x.get("quoteAsset") == "USDT" and x.get("contractType") == "PERPETUAL":
                        okx, mult = binance_to_okx(x["symbol"])
                        self._bmap.setdefault(okx, (x["symbol"], mult))
            except Exception:  # noqa: BLE001 — fall back to plain symbols
                pass
        base = inst.split("-")[0]
        return self._bmap.get(inst, (f"{base}USDT", 1.0))

    def positions(self) -> Dict[str, dict]:
        """Keyed by the Binance symbol; amt signed, in Binance units."""
        self._load()
        out = {}
        for p in self._req("GET", "/api/v5/account/positions", {"instType": "SWAP"}):
            pos = float(p.get("pos") or 0)
            inst = p.get("instId", "")
            if not pos or inst not in self._inst:
                continue
            if p.get("posSide") in ("long", "short"):
                pos = abs(pos) * (1 if p["posSide"] == "long" else -1)
            sym, mult = self._bsym(inst)
            ct = float(self._inst[inst]["ctVal"])
            out[sym] = {"amt": pos * ct / mult, "entry": float(p.get("avgPx") or 0) * mult,
                        "upnl": float(p.get("upl") or 0), "mark": float(p.get("markPx") or 0) * mult}
        return out

    # ------------------------------------------------------------------ setup
    def set_isolated(self, symbol: str) -> None:
        """Margin mode is chosen per order (tdMode=isolated) on OKX."""

    def set_leverage(self, symbol: str, lev: int, mgn_mode: str = "isolated") -> None:
        inst, _, _ = self._info(symbol)
        self._req("POST", "/api/v5/account/set-leverage", body={"instId": inst, "lever": str(int(lev)), "mgnMode": mgn_mode})

    # ------------------------------------------------------------------ orders
    def market(self, symbol: str, side: str, qty: float, reduce_only: bool = False,
               client_id: Optional[str] = None, td_mode: str = "isolated") -> dict:
        inst, mult, i = self._info(symbol)
        sz = self._contracts(symbol, qty)
        body = {"instId": inst, "tdMode": td_mode, "side": side.lower(), "ordType": "market", "sz": sz}
        if reduce_only:
            body["reduceOnly"] = True
        if client_id:
            body["clOrdId"] = re.sub(r"[^A-Za-z0-9]", "", client_id)[:32]
        d = self._req("POST", "/api/v5/trade/order", body=body)
        ord_id = d[0]["ordId"]
        avg, filled = 0.0, float(sz)
        for _ in range(5):                                       # market fills in ms; poll briefly for avgPx
            o = self._req("GET", "/api/v5/trade/order", {"instId": inst, "ordId": ord_id})[0]
            if o.get("avgPx"):
                avg, filled = float(o["avgPx"]), float(o.get("accFillSz") or sz)
                break
            time.sleep(0.3)
        ct = float(i["ctVal"])
        return {"avgPrice": str(avg * mult) if avg else "0", "executedQty": str(filled * ct / mult), "orderId": ord_id}

    def close_order(self, symbol: str, kind: str, side: str, trigger: float, client_id: Optional[str] = None) -> dict:
        """Reduce-only conditional order for the whole current position (market fill at mark-price trigger)."""
        inst, mult, i = self._info(symbol)
        pos = self.positions().get(symbol)
        if not pos:
            raise BinanceUMError(400, "nopos", "không có vị thế để đặt TP/SL", "/api/v5/trade/order-algo")
        px = _fmt(trigger / mult, float(i["tickSz"]))
        body = {"instId": inst, "tdMode": "isolated", "side": side.lower(), "ordType": "conditional",
                "sz": self._contracts(symbol, abs(pos["amt"])), "reduceOnly": True}
        if kind == "SL":
            body.update(slTriggerPx=px, slOrdPx="-1", slTriggerPxType="mark")
        else:
            body.update(tpTriggerPx=px, tpOrdPx="-1", tpTriggerPxType="mark")
        if client_id:
            body["algoClOrdId"] = re.sub(r"[^A-Za-z0-9]", "", client_id)[:32]
        return self._req("POST", "/api/v5/trade/order-algo", body=body)[0]

    def closed_pnl(self, symbol: str, since_ms: int) -> Optional[dict]:
        """Realized PnL (after fees and funding) of positions on this coin closed since `since_ms`.
        None until OKX lists the close in positions-history (it can lag a few seconds)."""
        inst, mult, _ = self._info(symbol)
        rows = [r for r in self._req("GET", "/api/v5/account/positions-history", {"instType": "SWAP", "instId": inst})
                if int(r.get("uTime") or 0) >= since_ms]
        if not rows:
            return None
        last = max(rows, key=lambda r: int(r.get("uTime") or 0))
        return {"pnl": sum(float(r.get("realizedPnl") or 0) for r in rows),
                "exit": float(last.get("closeAvgPx") or 0) * mult or None}

    def _pending(self, inst: Optional[str] = None) -> List[dict]:
        return self._req("GET", "/api/v5/trade/orders-algo-pending", {"ordType": "conditional", "instId": inst})

    def cancel_close_orders(self, symbol: str) -> None:
        inst, _, _ = self._info(symbol)
        algos = [{"algoId": a["algoId"], "instId": inst} for a in self._pending(inst)]
        if algos:
            self._req("POST", "/api/v5/trade/cancel-algos", body=algos)

    def open_close_orders(self, symbol: Optional[str] = None) -> List[dict]:
        out = []
        for a in self._pending(binance_to_okx(symbol)[0] if symbol else None):
            out.append({"symbol": self._bsym(a["instId"])[0], "clientAlgoId": a.get("algoClOrdId", ""),
                        "algoId": a["algoId"]})
        return out
