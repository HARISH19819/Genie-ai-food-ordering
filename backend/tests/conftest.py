"""Shared pytest fixtures providing a deterministic IST restaurant-hours clock.

Production behavior is unchanged: ``delivery_service.get_current_ist_time()``
always returns ``datetime.now(ZoneInfo("Asia/Kolkata"))`` outside tests.
By default, tests evaluate restaurant opening hours at ``12:00 PM IST`` so
suites pass identically regardless of the runner's wall-clock time. Tests that
explicitly verify closed/overnight hours can override ``set_ist_clock``.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.services import delivery_service

IST = ZoneInfo("Asia/Kolkata")
DEFAULT_TEST_IST_TIME = datetime(2026, 12, 22, 12, 0, 0, tzinfo=IST)


@pytest.fixture(autouse=True)
def deterministic_ist_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin ``get_current_ist_time()`` to 12:00 PM IST across all backend tests."""
    monkeypatch.setattr(
        delivery_service,
        "get_current_ist_time",
        lambda: DEFAULT_TEST_IST_TIME,
    )


@pytest.fixture
def set_ist_clock(monkeypatch: pytest.MonkeyPatch) -> Callable[[datetime], None]:
    """Allow a test to pin ``get_current_ist_time()`` to any specific IST instant."""

    def _set(dt: datetime) -> None:
        pinned = dt.astimezone(IST)
        monkeypatch.setattr(delivery_service, "get_current_ist_time", lambda: pinned)

    return _set
