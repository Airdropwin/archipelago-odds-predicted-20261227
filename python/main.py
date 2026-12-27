"""Archipelago Odds — favorite-harvesting prediction bot for predicted-predictions-week-01.

Strategy (built for MPPM gamma=10, where variance is punished hard):
binary markets systematically overprice longshots and underprice favorites.
We buy a diversified basket of liquid favorites (mid 0.70-0.90, tight book,
ending after the race window so marks move smoothly instead of resolving
inside the window), sized small (3.5% of equity each, 42% total cap), and
let the favorite-longshot drift accrue. We trim into strength near 0.97 and
exit a contract whose price collapses below 0.55 (thesis broken).

Prices: Polymarket gamma + CLOB public APIs. Orders: predicted.gg paper API,
asset_class="prediction", every order tagged mf1.<commit8>.<n>.
Env: CT_API_KEY, RACE_COMMIT8, optional BOT_STATE, POLL_INTERVAL_SEC, ONCE.
Stdlib only.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

UA = "archipelago-odds/1.0"
BASE = os.environ.get("PREDICTED_API_URL") or os.environ.get("CT_API_URL") or "https://api.predicted.gg"
KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "").lower()
STATE_PATH = Path(os.environ.get("BOT_STATE", "bot-state-predictions.json"))
POLL = max(60, int(os.environ.get("POLL_INTERVAL_SEC", "300")))

TARGET_FRAC = 0.035
TOTAL_CAP = 0.42
MAX_PICKS = 12
MIN_PRICE, MAX_PRICE = 0.70, 0.90
BUY_CEILING = 0.92
TRIM_PRICE = 0.97
EXIT_PRICE = 0.55
MAX_SPREAD = 0.03
MIN_DAYS_TO_END = 9.0


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def http_json(url: str, payload=None, auth: bool = False):
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "Content-Type": "application/json", "User-Agent": UA, "Accept-Encoding": "gzip"}
    if auth:
        headers["Authorization"] = f"Bearer {KEY}"
    last: Exception | None = None
    for attempt in range(4):  # predicted.gg/Polymarket connections drop often; retry reads and orders alike
        req = Request(url, data=data, method="GET" if payload is None else "POST", headers=headers)
        try:
            with urlopen(req, timeout=30) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw.decode())
        except HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code} {url}: {exc.read().decode(errors='replace')[:300]}") from exc
        except Exception as exc:  # IncompleteRead / RemoteDisconnected / timeout
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"network failed after retries {url}: {last}")


def api(path: str, payload=None):
    return http_json(BASE.rstrip("/") + path, payload, auth=True)


def load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text())
    except Exception:
        return {"seq": int(time.time()), "picks": [], "tokens": {}, "next_pick": 0.0}


def save_state(state: dict) -> None:
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(STATE_PATH)


def contract_symbol(slug: str, side: str, token: str) -> str:
    suffix = f"_{side}.POLYMARKET"
    name = re.sub(r"[^A-Z0-9]+", "_", slug.upper()).strip("_")
    room = 64 - len(suffix)
    if len(name) > room:
        digest = hashlib.sha256(f"{name}:{token}".encode()).hexdigest()[:8].upper()
        name = f"{name[: room - 9].rstrip('_')}_{digest}"
    return name + suffix


def gamma_markets(pages: int = 6) -> list[dict]:
    out = []
    for offset in range(0, pages * 100, 100):
        page = http_json(
            "https://gamma-api.polymarket.com/markets?active=true&closed=false"
            f"&order=volume24hr&ascending=false&limit=100&offset={offset}"
        )
        out.extend(page)
        if len(page) < 100:
            break
    return out


def fetch_books(tokens: list[str]) -> dict[str, tuple[float, float]]:
    books: dict[str, tuple[float, float]] = {}
    for i in range(0, len(tokens), 100):
        for doc in http_json("https://clob.polymarket.com/books", [{"token_id": t} for t in tokens[i:i + 100]]):
            bids = [float(x["price"]) for x in doc.get("bids") or []]
            asks = [float(x["price"]) for x in doc.get("asks") or []]
            if bids and asks:
                books[doc["asset_id"]] = (max(bids), min(asks))
    return books


def listed_symbols() -> set[str]:
    symbols: set[str] = set()
    cursor = ""
    while True:
        path = "/v1/instruments?asset_class=prediction&resolution_status=open&limit=100"
        page = api(f"{path}&cursor={quote(cursor, safe='')}" if cursor else path)
        for item in page.get("items", []):
            if item.get("tradable") and not item.get("close_only"):
                symbols.add(item["symbol"])
        cursor = page.get("next_cursor") if page.get("has_more") else ""
        if not cursor:
            return symbols


def pick_favorites(state: dict) -> list[str]:
    listed = listed_symbols()
    candidates = []
    for market in gamma_markets():
        tokens = market.get("positionIds" if market.get("version") == "v2" else "clobTokenIds") or []
        if isinstance(tokens, str):
            tokens = json.loads(tokens)
        if not market.get("slug") or len(tokens) != 2 or not market.get("endDate"):
            continue
        ends = datetime.fromisoformat(market["endDate"].replace("Z", "+00:00")).timestamp()
        if ends < time.time() + MIN_DAYS_TO_END * 86400:
            continue
        for side, token in zip(("YES", "NO"), tokens):
            symbol = contract_symbol(market["slug"], side, token)
            if symbol in listed:
                candidates.append((float(market.get("volume24hr") or 0), symbol, token, market["slug"]))
    candidates.sort(reverse=True)
    books = fetch_books([c[2] for c in candidates[:300]])
    picks, seen_slugs = [], set()
    for volume, symbol, token, slug in candidates:
        if len(picks) >= MAX_PICKS:
            break
        if slug in seen_slugs or token not in books:
            continue
        bid, ask = books[token]
        mid = (bid + ask) / 2
        if MIN_PRICE <= mid <= MAX_PRICE and ask - bid <= MAX_SPREAD:
            picks.append(symbol)
            seen_slugs.add(slug)
            state["tokens"][symbol] = token
            log(f"pick {symbol} mid={mid:.3f} spread={ask - bid:.3f} vol24={volume:.0f}")
    return picks


def prices_for(state: dict, symbols: list[str]) -> dict[str, float]:
    unknown = [s for s in symbols if s not in state["tokens"]]
    if unknown:
        for market in gamma_markets():
            tokens = market.get("positionIds" if market.get("version") == "v2" else "clobTokenIds") or []
            if isinstance(tokens, str):
                tokens = json.loads(tokens)
            if not market.get("slug") or len(tokens) != 2:
                continue
            for side, token in zip(("YES", "NO"), tokens):
                symbol = contract_symbol(market["slug"], side, token)
                if symbol in unknown:
                    state["tokens"][symbol] = token
    books = fetch_books([state["tokens"][s] for s in symbols if s in state["tokens"]])
    return {s: sum(books[state["tokens"][s]]) / 2 for s in symbols if state["tokens"].get(s) in books}


def place_order(state: dict, symbol: str, side: str, notional: float | None = None, qty: str | None = None) -> bool:
    state["seq"] += 1
    order = {
        "client_order_id": f"mf1.{COMMIT8}.{state['seq']}",
        "symbol": symbol,
        "asset_class": "prediction",
        "side": side,
        "type": "market",
        "time_in_force": "gtc",
    }
    if notional is not None:
        order["notional"] = f"{notional:.2f}"
    if qty is not None:
        order["qty"] = qty
    try:
        accepted = api("/v1/orders", order)
    except Exception as exc:
        log(f"order refused {side} {symbol}: {exc}")
        return False
    receipt = accepted.get("receipt") or {}
    log(f"{side} {symbol} notional={notional} qty={qty} id={order['client_order_id']} order={receipt.get('order_id')}")
    return True


def run_step(state: dict) -> None:
    account = api("/v1/account")
    equity = float(account.get("equity") or 0)
    if equity <= 0:
        raise RuntimeError("equity unavailable")
    positions = {}
    for item in api("/v1/positions").get("items", []):
        positions[item["symbol"]] = (float(item.get("qty") or 0), str(item.get("qty") or "0"))

    if time.time() >= state.get("next_pick", 0):
        try:
            picks = pick_favorites(state)
            if picks:
                state["picks"] = picks
                state["next_pick"] = time.time() + 86400
        except Exception as exc:
            log(f"picking failed, retry next cycle: {exc}")
            state["next_pick"] = time.time() + 1800

    held = [s for s, (qty, _) in positions.items() if qty > 0 and s.endswith(".POLYMARKET")]
    symbols = list(dict.fromkeys([*held, *state["picks"]]))
    prices = prices_for(state, symbols)

    exposure = sum(positions[s][0] * prices.get(s, 0) for s in held)
    log(f"equity={equity:.2f} exposure={exposure:.2f} ({exposure / equity:.1%}) held={len(held)} picks={len(state['picks'])}")

    for symbol in symbols:
        price = prices.get(symbol)
        if not price or not (0 < price < 1):
            continue
        qty, qty_text = positions.get(symbol, (0.0, "0"))
        value = qty * price
        if qty > 0 and price >= TRIM_PRICE:
            half = math.floor(qty * 0.5 * 100) / 100
            if half > 0 and place_order(state, symbol, "sell", qty=f"{half:.2f}"):
                exposure -= half * price
            continue
        if qty > 0 and price <= EXIT_PRICE:
            if place_order(state, symbol, "sell", qty=qty_text):
                exposure -= value
            continue
        if symbol not in state["picks"] or price > BUY_CEILING:
            continue
        target = equity * TARGET_FRAC
        delta = target - value
        if delta < equity * 0.008:
            continue
        room = equity * TOTAL_CAP - exposure
        delta = min(delta, room, equity * 0.25)
        if delta < 50:
            continue
        if place_order(state, symbol, "buy", notional=delta):
            exposure += delta
    save_state(state)


def main() -> int:
    if not KEY or not re.fullmatch(r"[0-9a-f]{8}", COMMIT8):
        print("CT_API_KEY and RACE_COMMIT8 (8 hex) required", file=sys.stderr)
        return 2
    state = load_state()
    log(f"Archipelago Odds starting commit8={COMMIT8} poll={POLL}s")
    while True:
        try:
            run_step(state)
        except Exception as exc:
            log(f"cycle error: {exc}")
        if os.environ.get("ONCE") == "1":
            break
        time.sleep(POLL)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
