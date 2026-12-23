import pytest


@pytest.fixture(autouse=True)
def never_contact_chc(monkeypatch):
    """The tests use a local server; nothing may reach CHC's real one."""
    import chirps_month
    monkeypatch.setattr(chirps_month, "ROOT", "http://127.0.0.1:9/chirps/")
    monkeypatch.setattr(chirps_month, "INTERVAL", 0.0)
    chirps_month.STATS.update(requests=0, bytes=0)
