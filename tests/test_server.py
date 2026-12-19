from __future__ import annotations

import base64
from pathlib import Path
from urllib.parse import quote

from fastapi.testclient import TestClient
from pydantic import SecretStr

from offroad_scraper.config import Settings
from offroad_scraper.server import create_app

ICS_BYTES = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"

PASSWORD = "correct-horse-battery-staple"


def _write_calendar(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "trips.ics").write_bytes(ICS_BYTES)


def _client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings), base_url="https://offroad.mulgore.pl")


def _auth(username: str, password: str) -> dict[str, str]:
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def test_healthz(settings: Settings) -> None:
    with _client(settings) as client:
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


def test_readyz_not_ready(settings: Settings) -> None:
    with _client(settings) as client:
        assert client.get("/readyz").status_code == 503


def test_readyz_ready(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        assert client.get("/readyz").status_code == 200


def test_trips_ics_requires_auth(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        response = client.get("/trips.ics")
        assert response.status_code == 401
        assert "Basic" in response.headers["www-authenticate"]


def test_trips_ics_wrong_password(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        response = client.get("/trips.ics", headers=_auth("user@example.com", "nope"))
        assert response.status_code == 401


def test_trips_ics_wrong_password_non_ascii(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        response = client.get("/trips.ics", headers=_auth("user@example.com", "pässwörd"))
        assert response.status_code == 401


def test_trips_ics_unknown_email(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        response = client.get("/trips.ics", headers=_auth("evil@example.com", PASSWORD))
        assert response.status_code == 401


def test_trips_ics_unknown_non_ascii_email(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        response = client.get("/trips.ics", headers=_auth("użytkownik@example.com", PASSWORD))
        assert response.status_code == 401


def test_trips_ics_unicode_password(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    password = "hasło-✓"
    unicode_settings = settings.model_copy(update={"ics_auth_password": SecretStr(password)})
    with _client(unicode_settings) as client:
        ok = client.get("/trips.ics", headers=_auth("user@example.com", password))
        assert ok.status_code == 200
        assert ok.content == ICS_BYTES
        bad = client.get("/trips.ics", headers=_auth("user@example.com", "hasło-✗"))
        assert bad.status_code == 401


def test_trips_ics_ok(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        response = client.get("/trips.ics", headers=_auth("user@example.com", PASSWORD))
        assert response.status_code == 200
        assert response.content == ICS_BYTES
        assert response.headers["content-type"].startswith("text/calendar")
        assert response.headers["cache-control"] == "public, max-age=60"
        assert response.headers["x-published-ttl"] == "3600"


def test_trips_ics_email_case_insensitive(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        response = client.get("/trips.ics", headers=_auth("ADMIN@example.com", PASSWORD))
        assert response.status_code == 200


def test_trips_ics_etag_304(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        first = client.get("/trips.ics", headers=_auth("user@example.com", PASSWORD))
        etag = first.headers["etag"]
        second = client.get(
            "/trips.ics",
            headers={**_auth("user@example.com", PASSWORD), "If-None-Match": etag},
        )
        assert second.status_code == 304
        assert second.content == b""


def test_trips_ics_if_modified_since_304(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        first = client.get("/trips.ics", headers=_auth("user@example.com", PASSWORD))
        last_modified = first.headers["last-modified"]
        second = client.get(
            "/trips.ics",
            headers={**_auth("user@example.com", PASSWORD), "If-Modified-Since": last_modified},
        )
        assert second.status_code == 304


def test_token_route(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        response = client.get("/ics/topsecret-token")
        assert response.status_code == 200
        assert response.content == ICS_BYTES


def test_token_route_wrong_token(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        assert client.get("/ics/wrong-token").status_code == 404


def test_token_route_non_ascii_request_token(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        assert client.get("/ics/%C4%85").status_code == 404


def test_token_route_unicode_token(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    secret = "tajne-ą-✓"
    unicode_settings = settings.model_copy(update={"subscription_token": SecretStr(secret)})
    with _client(unicode_settings) as client:
        ok = client.get("/ics/" + quote(secret, safe=""))
        assert ok.status_code == 200
        assert ok.content == ICS_BYTES
        wrong = client.get("/ics/" + quote("tajne-ą-✗", safe=""))
        assert wrong.status_code == 404
        ascii_wrong = client.get("/ics/ascii-only")
        assert ascii_wrong.status_code == 404


def test_token_route_disabled(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    no_token = settings.model_copy(update={"subscription_token": None})
    with _client(no_token) as client:
        assert client.get("/ics/topsecret-token").status_code == 404


def test_trips_ics_fails_closed_when_no_password(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    no_auth = settings.model_copy(update={"ics_auth_password": None})
    with _client(no_auth) as client:
        assert client.get("/trips.ics").status_code == 503


def test_security_headers(settings: Settings) -> None:
    with _client(settings) as client:
        response = client.get("/healthz")
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert response.headers["content-security-policy"] == "default-src 'none'"


def test_security_headers_on_error_responses(settings: Settings) -> None:
    _write_calendar(settings.output_dir)
    with _client(settings) as client:
        response = client.get("/trips.ics")
        assert response.status_code == 401
        assert response.headers["x-content-type-options"] == "nosniff"


def test_security_headers_include_hsts(settings: Settings) -> None:
    with _client(settings) as client:
        response = client.get("/healthz")
        assert response.headers["strict-transport-security"] == "max-age=31536000"


def test_trailing_slash_redirects_are_relative(settings: Settings) -> None:
    with _client(settings) as client:
        ics_response = client.get("/ics/topsecret-token/", follow_redirects=False)
        assert ics_response.status_code == 307
        assert ics_response.headers["location"] == "/ics/topsecret-token"

        trips_response = client.get("/trips.ics/", follow_redirects=False)
        assert trips_response.status_code == 307
        assert trips_response.headers["location"] == "/trips.ics"


def test_trailing_slash_redirect_quotes_token(settings: Settings) -> None:
    unicode_settings = settings.model_copy(update={"subscription_token": SecretStr("tajne-ą")})
    with _client(unicode_settings) as client:
        response = client.get("/ics/tajne-%C4%85/", follow_redirects=False)
        assert response.status_code == 307
        assert response.headers["location"] == "/ics/tajne-%C4%85"


def test_rejects_unknown_or_malformed_host(settings: Settings) -> None:
    with _client(settings) as client:
        for host in ("evil.example", "offroad.mulgore.pl:99999", "offroad.mulgore.pl:notaport"):
            response = client.get("/healthz", headers={"host": host})
            assert response.status_code == 400
            assert response.headers["strict-transport-security"] == "max-age=31536000"


def test_allows_ip_host_for_kubelet_probes(settings: Settings) -> None:
    client = TestClient(create_app(settings), base_url="http://10.0.0.42:8080")
    with client:
        assert client.get("/healthz").status_code == 200
