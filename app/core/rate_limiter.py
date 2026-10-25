"""Simple in-memory rate limiter (replace with Redis in production).

Usage:
    limiter = RateLimiter(max_requests=60, window_seconds=60)
    allowed, remaining, reset = limiter.check("user:123")
"""

import time
from collections import defaultdict
from typing import Tuple

from fastapi import Request


def get_client_ip(request: Request) -> str:
    """Resolve the originating client IP behind Vercel/proxies."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    return request.client.host if request.client else "unknown"


class RateLimiter:
    """Sliding window rate limiter using in-memory storage."""

    def __init__(self, max_requests: int = 60, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, list[float]] = defaultdict(list)
        self._last_cleanup = time.time()

    def check(self, key: str) -> Tuple[bool, int, int]:
        """Check if a request is allowed.

        Returns:
            Tuple of (allowed, remaining_requests, reset_time_seconds)
        """
        now = time.time()
        window_start = now - self.window_seconds

        # Clean old entries
        self._buckets[key] = [t for t in self._buckets[key] if t > window_start]

        # Periodically drop stale keys so spoofed/rotating IPs cannot grow memory forever.
        if now - self._last_cleanup >= self.window_seconds:
            for bucket_key in list(self._buckets):
                if bucket_key == key:
                    continue
                bucket = self._buckets[bucket_key]
                if not bucket or bucket[-1] <= window_start:
                    del self._buckets[bucket_key]
            self._last_cleanup = now

        if len(self._buckets[key]) >= self.max_requests:
            reset_in = int(self.window_seconds - (now - self._buckets[key][0]))
            return False, 0, reset_in

        self._buckets[key].append(now)
        remaining = self.max_requests - len(self._buckets[key])
        return True, remaining, 0

    def reset(self, key: str) -> None:
        """Reset the rate limit for a key."""
        self._buckets.pop(key, None)


# Global instances
auth_limiter = RateLimiter(max_requests=100, window_seconds=60)  # 100 req/min for auth
api_limiter = RateLimiter(max_requests=1000, window_seconds=60)  # 1000 req/min for general API
