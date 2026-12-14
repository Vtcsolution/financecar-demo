"""Small guards: how often one visitor or one address may do something. Taken from the CRM."""

import time
from collections import defaultdict, deque

from fastapi import Request


class Limiter:
    """At most `count` hits per key in `seconds`. In memory: enough for one server."""

    def __init__(self, count: int, seconds: int):
        self.count, self.seconds = count, seconds
        self.hits: dict[str, deque] = defaultdict(deque)

    def ok(self, key: str) -> bool:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.seconds:
            q.popleft()
        if len(q) >= self.count:
            return False
        q.append(now)
        if len(self.hits) > 50_000:
            self.hits.clear()
        return True


def client_ip(request: Request) -> str:
    """nginx on the same server sets X-Real-IP; anything else could be made up."""
    peer = request.client.host if request.client else ""
    if peer in {"127.0.0.1", "::1"}:
        return request.headers.get("x-real-ip") or peer
    return peer
