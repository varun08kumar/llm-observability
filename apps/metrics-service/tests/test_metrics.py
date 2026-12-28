import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app
from app.repositories.metrics_repository import MetricsRepository, _rate
from app.window import available_windows, resolve_window

ENDPOINTS = ["providers", "models", "latency", "throughput", "errors", "tokens", "dashboard"]


class FakeDatabase:
    """Records every query and answers each one with `rows`."""

    def __init__(self, rows=()):
        self.rows = list(rows)
        self.queries = []

    @asynccontextmanager
    async def session(self):
        yield self

    async def execute(self, sql, params):
        self.queries.append((str(sql), params))
        return self

    def mappings(self):
        return self

    def all(self):
        return [dict(row) for row in self.rows]


def token(user_id="user-1", kind="access", secret=None, expires_in=60):
    settings = get_settings()
    claims = {"sub": user_id, "type": kind, "exp": datetime.now(UTC) + timedelta(seconds=expires_in)}
    return jwt.encode(claims, secret or settings.jwt_secret, algorithm=settings.jwt_algorithm)


@pytest.fixture
def db():
    return FakeDatabase()


@pytest.fixture
def client(db):
    app = create_app()
    app.state.database = db  # no `with`, so the real database is never opened
    return TestClient(app)


@pytest.mark.parametrize("endpoint", ENDPOINTS)
def test_signed_out_requests_are_refused(client, db, endpoint):
    assert client.get(f"/metrics/{endpoint}").status_code == 401
    assert db.queries == []


@pytest.mark.parametrize(
    "bad",
    [
        "not-a-token",
        token(secret="someone-elses-secret-of-enough-length"),
        token(expires_in=-60),
        token(kind="refresh"),
    ],
    ids=["garbage", "wrong-secret", "expired", "refresh-token"],
)
def test_bad_tokens_are_refused(client, db, bad):
    client.cookies.set("access_token", bad)
    assert client.get("/metrics/dashboard").status_code == 401
    assert db.queries == []


@pytest.mark.parametrize("endpoint", ENDPOINTS)
def test_every_query_is_limited_to_the_signed_in_user(client, db, endpoint):
    client.cookies.set("access_token", token("user-42"))
    # A user_id in the URL must not change whose data is read.
    assert client.get(f"/metrics/{endpoint}?user_id=someone-else").status_code == 200
    assert db.queries
    for sql, params in db.queries:
        assert "user_id = :user_id" in sql
        assert params["user_id"] == "user-42"


def test_dashboard_with_no_data(client):
    client.cookies.set("access_token", token())
    body = client.get("/metrics/dashboard").json()
    assert body["window"] == "24h"
    assert body["available_windows"] == ["15m", "1h", "6h", "24h", "7d", "30d"]
    assert body["summary"]["error_rate"] == 0.0
    assert body["summary"]["requests_per_second"] == 0.0
    assert body["providers"] == []


@pytest.mark.parametrize(
    ("key", "lookback"),
    [
        ("15m", timedelta(minutes=15)),
        ("1h", timedelta(hours=1)),
        ("6h", timedelta(hours=6)),
        ("24h", timedelta(hours=24)),
        ("7d", timedelta(days=7)),
        ("30d", timedelta(days=30)),
    ],
)
def test_each_time_filter_looks_back_the_right_amount(key, lookback):
    window = resolve_window(key)
    assert window.key == key
    assert window.lookback_seconds == lookback.total_seconds()
    assert abs(datetime.now(UTC) - lookback - window.since) < timedelta(seconds=5)
    assert 0 < window.bucket_seconds < window.lookback_seconds


@pytest.mark.parametrize("key", [None, "", "2y", "7D", "1h; DROP TABLE inference_logs"])
def test_unknown_time_filter_falls_back_to_24_hours(key):
    assert resolve_window(key).key == "24h"
    assert "24h" in available_windows()


@pytest.mark.parametrize(
    ("errors", "total", "expected"),
    [(0, 10, 0.0), (1, 4, 0.25), (1, 3, 0.3333), (5, 0, 0.0), (None, None, 0.0)],
)
def test_error_rate(errors, total, expected):
    assert _rate(errors, total) == expected


def test_providers_include_their_error_rate():
    repo = MetricsRepository(FakeDatabase([{"provider": "groq", "requests": 8, "errors": 2}]))
    rows = asyncio.run(repo.providers(resolve_window("1h"), "user-1"))
    assert rows[0]["error_rate"] == 0.25
