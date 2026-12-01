from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


def rate_limit(bucket: str, limit: int = 30, window_seconds: int = 60):
    """Small in-process limiter. Good enough for a single-node deployment."""

    def dependency(request: Request) -> None:
        client = request.client.host if request.client else "unknown"
        key = f"{bucket}:{client}"
        now = time.time()
        queue = _BUCKETS[key]
        while queue and now - queue[0] > window_seconds:
            queue.popleft()
        if len(queue) >= limit:
            raise HTTPException(status_code=429, detail="Rate limit exceeded. Try again shortly.")
        queue.append(now)

    return dependency
