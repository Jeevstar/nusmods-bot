import sys
from pathlib import Path

import pytest

# Let the tests import bot modules (nusmods, schedule, db...) from the project folder.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def no_real_weather(monkeypatch):
    """Tests never call the real weather API: the forecast is 'no data' unless a test says otherwise."""
    import weather

    async def no_forecast():
        return []

    monkeypatch.setattr(weather, "get_periods", no_forecast)
