"""Live trade prices: one shared Finnhub websocket, fanned out to Server-Sent-Event clients.

The API key stays here; browsers only see {symbol, price, time} events. The socket is opened when the first
client subscribes and closed when the last one leaves, so nothing streams while no stock page is open.
"""
from __future__ import annotations

import asyncio
import json
import logging

from .config import FINNHUB_API_KEY

log = logging.getLogger(__name__)
URL = "wss://ws.finnhub.io?token="


class LiveFeed:
    def __init__(self) -> None:
        self.subs: dict[str, set[asyncio.Queue]] = {}
        self.last: dict[str, dict] = {}
        self.ws = None
        self.task: asyncio.Task | None = None

    async def _send(self, kind: str, symbol: str) -> None:
        if self.ws is not None:
            try:
                await self.ws.send(json.dumps({"type": kind, "symbol": symbol}))
            except Exception:  # the reader loop reconnects and resubscribes
                pass

    async def subscribe(self, symbol: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=50)
        first = symbol not in self.subs
        self.subs.setdefault(symbol, set()).add(q)
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._run())
        elif first:
            await self._send("subscribe", symbol)
        if symbol in self.last:
            q.put_nowait(self.last[symbol])
        return q

    async def unsubscribe(self, symbol: str, q: asyncio.Queue) -> None:
        group = self.subs.get(symbol)
        if group is None:
            return
        group.discard(q)
        if not group:
            del self.subs[symbol]
            await self._send("unsubscribe", symbol)

    def _publish(self, trade: dict) -> None:
        event = {"symbol": trade["s"], "price": trade["p"], "time": trade["t"]}
        self.last[trade["s"]] = event
        for q in self.subs.get(trade["s"], ()):
            if q.full():  # a slow client only needs the newest price
                q.get_nowait()
            q.put_nowait(event)

    async def _run(self) -> None:
        import websockets

        delay = 2
        while self.subs:
            try:
                async with websockets.connect(URL + FINNHUB_API_KEY, open_timeout=15, ping_interval=20) as ws:
                    self.ws, delay = ws, 2
                    for symbol in list(self.subs):
                        await self._send("subscribe", symbol)
                    async for raw in ws:
                        msg = json.loads(raw)
                        if msg.get("type") == "trade":
                            for trade in msg.get("data") or []:
                                self._publish(trade)
                        if not self.subs:
                            break
            except Exception as exc:
                # Never log the URL: it carries the API key.
                log.warning("Live price feed disconnected (%s); retrying in %ss", type(exc).__name__, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 60)
            finally:
                self.ws = None


feed = LiveFeed()
