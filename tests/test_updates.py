import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.paths import APP_VERSION
from backend.updates import RELEASES_URL, check_for_update


@pytest.mark.parametrize(
    "latest, newer",
    [("v0.3.2", True), ("0.4.0", True), ("v0.3.1", False), ("v0.2.9", False), ("v0.10.0", True), ("Pre-Release", False), ("", False)],
)
def test_newer_only_when_latest_is_higher(latest, newer):
    assert check_for_update("0.3.1", fetch=lambda: {"tag_name": latest})["newer"] is newer


def test_result_points_at_the_releases_page():
    assert check_for_update("0.3.1", fetch=lambda: {"tag_name": "v9.9.9"})["url"] == RELEASES_URL


def test_version_endpoint():
    assert TestClient(main.create_app()).get("/api/version").json() == {"version": APP_VERSION}


def test_update_check_endpoint_reports_a_network_failure(monkeypatch):
    def boom(_current):
        raise OSError("offline")

    monkeypatch.setattr(main, "check_for_update", boom)
    resp = TestClient(main.create_app()).get("/api/update-check")
    assert resp.status_code == 502
    assert "GitHub" in resp.json()["detail"]


def test_open_releases_opens_only_the_fixed_page(monkeypatch):
    opened = []
    monkeypatch.setattr(main.webbrowser, "open", lambda url, *a, **k: opened.append(url))
    assert TestClient(main.create_app()).post("/api/open-releases").json() == {"ok": True}
    assert opened == [RELEASES_URL]


def test_no_published_release_counts_as_nothing_newer(monkeypatch):
    import io
    import urllib.error

    from backend import updates

    def not_found(*a, **k):
        raise urllib.error.HTTPError("u", 404, "Not Found", {}, io.BytesIO())

    monkeypatch.setattr(updates.urllib.request, "urlopen", not_found)
    assert check_for_update("0.3.1")["newer"] is False
