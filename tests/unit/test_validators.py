"""Unit tests for utility validators."""

import pytest
from app.utils.validators import validate_phone, validate_pincode, validate_amount


class TestPhoneValidator:
    def test_valid_phone(self):
        assert validate_phone("+919999999999") == "+919999999999"

    def test_phone_without_plus(self):
        result = validate_phone("919999999999")
        assert result.startswith("+")

    def test_invalid_phone_too_short(self):
        with pytest.raises(ValueError):
            validate_phone("123")


class TestPincodeValidator:
    def test_valid_pincode(self):
        assert validate_pincode("560001") == "560001"

    def test_invalid_pincode(self):
        with pytest.raises(ValueError):
            validate_pincode("5600")


class TestAmountValidator:
    def test_valid_amount(self):
        assert validate_amount(100.50) == 100.50

    def test_negative_amount(self):
        with pytest.raises(ValueError):
            validate_amount(-100)
