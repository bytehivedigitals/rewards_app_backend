"""Unit tests for authentication utilities."""

import pytest
from app.core.security import hash_password, verify_password, create_access_token, decode_token
from uuid import uuid4


class TestPasswordHashing:
    def test_hash_and_verify(self):
        password = "Test@123"
        hashed = hash_password(password)
        assert hashed != password
        assert verify_password(password, hashed)

    def test_wrong_password_fails(self):
        hashed = hash_password("CorrectPassword")
        assert not verify_password("WrongPassword", hashed)


class TestJWT:
    def test_create_and_decode_token(self):
        user_id = uuid4()
        token = create_access_token(user_id, "CONTRACTOR")
        payload = decode_token(token)
        assert payload["sub"] == str(user_id)
        assert payload["role"] == "CONTRACTOR"
        assert payload["type"] == "access"

    def test_invalid_token_raises(self):
        with pytest.raises(ValueError):
            decode_token("invalid.token.here")
