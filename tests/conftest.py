"""Pytest configuration and fixtures."""

import pytest
import os
import sys

# Ensure the backend app is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
