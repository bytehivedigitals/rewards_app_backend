"""Simple in-memory rate limiter (replace with Redis in production).

Usage:
    limiter = RateLimiter(max_requests=60, window_seconds=60)
    allowed, remaining, reset = limiter.check("user:123")
"""

import time
from collections import defaultdict
from typing import Tuple


class RateLimiter:
    """Sliding window rate limiter using in-memory storage."""

    def __init__(self, max_requests: int = 60, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, list[float]] = defaultdict(list)

    def check(self, key: str) -> Tuple[bool, int, int]:
        """Check if a request is allowed.

        Returns:
            Tuple of (allowed, remaining_requests, reset_time_seconds)
        """
        now = time.time()
        window_start = now - self.window_seconds

        # Clean old entries
        self._buckets[key] = [t for t in self._buckets[key] if t > window_start]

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
auth_limiter = RateLimiter(max_requests=10, window_seconds=60)  # 10 req/min for auth
api_limiter = RateLimiter(max_requests=60, window_seconds=60)  # 60 req/min for general API
