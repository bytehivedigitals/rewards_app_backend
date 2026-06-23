"""Unit tests for the in-memory rate limiter."""

from app.core.rate_limiter import RateLimiter


class TestRateLimiter:
    def test_allows_within_limit(self):
        limiter = RateLimiter(max_requests=5, window_seconds=60)
        for _ in range(5):
            allowed, remaining, reset = limiter.check("test_key")
            assert allowed is True
            assert remaining >= 0

    def test_blocks_over_limit(self):
        limiter = RateLimiter(max_requests=3, window_seconds=60)
        for _ in range(3):
            limiter.check("test_key")

        allowed, remaining, reset = limiter.check("test_key")
        assert allowed is False
        assert remaining == 0
        assert reset > 0

    def test_different_keys_independent(self):
        limiter = RateLimiter(max_requests=2, window_seconds=60)
        limiter.check("key_a")
        limiter.check("key_a")

        # key_b should be fine
        allowed, _, _ = limiter.check("key_b")
        assert allowed is True

        # key_a should be blocked
        allowed, _, _ = limiter.check("key_a")
        assert allowed is False

    def test_reset(self):
        limiter = RateLimiter(max_requests=2, window_seconds=60)
        limiter.check("key")
        limiter.check("key")
        limiter.reset("key")

        allowed, _, _ = limiter.check("key")
        assert allowed is True
