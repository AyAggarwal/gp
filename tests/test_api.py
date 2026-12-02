"""The API: only a signed-in person reads or decides, a decision's effect runs once it stands, tasks are typed."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from gpai.api.app import create_app
from gpai.api.auth import Authenticator
from runtime.db import session
from runtime.models import Review, Run
from runtime.settings import IssuerSettings

ISSUER = IssuerSettings(
    issuer="https://issuer.test/v2.0",
    discovery="https://issuer.test/.well-known/openid-configuration",
    audience="api-app",
    ui_client="ui-app",
)
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def fetch(url: str) -> Mapping[str, Any]:
    if url == ISSUER.discovery:
        return {"issuer": ISSUER.issuer, "jwks_uri": "https://issuer.test/keys"}
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    return {"keys": [{**jwk, "kid": "k1", "use": "sig", "alg": "RS256"}]}


def token(**overrides: Any) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER.issuer,
        "aud": ISSUER.audience,
        "sub": "s",
        "oid": "oid-1",
        "azp": ISSUER.ui_client,
        "scp": "access_as_user",
        "name": "Estimator",
        "iat": now,
        "exp": now + 600,
        **overrides,
    }
    return "Bearer " + jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "k1"})


@pytest.fixture
def effects() -> list[str]:
    return []


@pytest.fixture
def client(engine: Engine, effects: list[str]) -> TestClient:
    app = create_app(
        engine,
        Authenticator((ISSUER,), fetch),
        after_decide={"draft_outreach": lambda r: effects.append(f"{r.status}:{r.item}")},
    )
    return TestClient(app)


def a_review(engine: Engine) -> str:
    with session(engine) as s:
        s.add(Run(id="wf-1", function="draft_outreach", version="v", model="m", input={}, status="succeeded"))
        s.flush()
        review = Review(run_id="wf-1", function="draft_outreach", item="sub-7", proposed={"subject": "Bid"})
        s.add(review)
        s.flush()
        return str(review.id)


def test_nothing_is_readable_without_a_trusted_token(client: TestClient) -> None:
    assert client.get("/api/reviews").status_code == 401
    assert client.get("/api/reviews", headers={"Authorization": token(azp="other-app")}).status_code == 401
    assert client.get("/api/reviews", headers={"Authorization": token(scp="")}).status_code == 401
    assert client.get("/api/me", headers={"Authorization": token()}).json() == {"id": "oid-1", "name": "Estimator"}


def test_a_decision_is_recorded_with_the_person_and_its_effect_runs_once(
    client: TestClient, engine: Engine, effects: list[str]
) -> None:
    review_id = a_review(engine)
    me = {"Authorization": token()}
    assert [r["id"] for r in client.get("/api/reviews", headers=me).json()] == [review_id]

    decided = client.post(f"/api/reviews/{review_id}/decide", json={"verdict": "accept"}, headers=me)
    assert decided.status_code == 200
    assert decided.json()["reviewer"] == "person:oid-1"
    assert effects == ["accepted:sub-7"]
    again = client.post(f"/api/reviews/{review_id}/decide", json={"verdict": "accept"}, headers=me)
    assert again.status_code == 409
    assert effects == ["accepted:sub-7"]


def test_a_task_is_typed_and_its_graph_is_checked(client: TestClient) -> None:
    me = {"Authorization": token()}
    spec = {
        "title": "Say hello",
        "goal": "Add hello.txt so the greeting exists.",
        "files": [{"path": "hello.txt", "kind": "create"}],
        "acceptance": [{"path": "tests/test_hello.py", "name": "test_hello", "asserts": "hello.txt says hi"}],
    }
    assert client.post("/api/tasks", json={"spec": {**spec, "files": []}}, headers=me).status_code == 422
    first = client.post("/api/tasks", json={"spec": spec, "ready": True}, headers=me).json()
    second = client.post("/api/tasks", json={"spec": spec, "blocked_by": [first["id"]]}, headers=me).json()
    assert (first["status"], second["blocked_by"]) == ("ready", [first["id"]])
    assert client.post("/api/tasks", json={"spec": spec, "blocked_by": [999]}, headers=me).status_code == 409
