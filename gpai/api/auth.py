"""Who is calling: a verified bearer token from a trusted issuer (Entra), never the request body.

People sign in through the UI's own app registration and carry the API's scope; their id is the token's immutable
object id. There is no development bypass: tests use their own issuer.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

from runtime.settings import IssuerSettings

Fetch = Callable[[str], Mapping[str, Any]]
LEEWAY_S = 60


class AuthError(Exception):
    pass


@dataclass(frozen=True)
class Person:
    id: str  # the object id (oid)
    name: str

    @property
    def reviewer(self) -> str:
        return f"person:{self.id}"


def fetch_json(url: str) -> Mapping[str, Any]:
    response = httpx.get(url, timeout=10.0)
    response.raise_for_status()
    data: Mapping[str, Any] = response.json()
    return data


class _Keys(jwt.PyJWKClient):
    """PyJWT's key client, with discovery read once and the fetch behind a seam tests can replace."""

    def __init__(self, issuer: IssuerSettings, fetch: Fetch) -> None:
        super().__init__(issuer.discovery, cache_keys=True, lifespan=3600, timeout=10)
        self._issuer = issuer
        self._fetch = fetch
        self._resolved = False

    def fetch_data(self) -> Any:
        if not self._resolved:
            discovery = self._fetch(self._issuer.discovery)
            if discovery.get("issuer") != self._issuer.issuer or "jwks_uri" not in discovery:
                raise AuthError("the issuer's discovery document does not match its settings")
            self.uri = str(discovery["jwks_uri"])
            self._resolved = True
        return self._fetch(self.uri)


class Authenticator:
    def __init__(self, issuers: tuple[IssuerSettings, ...], fetch: Fetch = fetch_json) -> None:
        self.issuers = {i.issuer: (i, _Keys(i, fetch)) for i in issuers}

    def person(self, authorization: str | None) -> Person:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise AuthError("not signed in")
        token = authorization.split(" ", 1)[1].strip()
        try:
            unverified = jwt.decode(token, options={"verify_signature": False})
        except jwt.PyJWTError as exc:
            raise AuthError(f"malformed token: {exc}") from exc
        if unverified.get("iss") not in self.issuers:
            raise AuthError("tokens from that issuer are not trusted here")
        issuer, keys = self.issuers[unverified["iss"]]
        try:
            key = keys.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                audience=issuer.audience,
                issuer=issuer.issuer,
                leeway=LEEWAY_S,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except (jwt.PyJWTError, httpx.HTTPError) as exc:
            raise AuthError(f"invalid token: {exc}") from exc
        if issuer.user_scope not in str(claims.get("scp") or "").split():
            raise AuthError(f"a person's token must carry the {issuer.user_scope!r} scope")
        if claims.get("azp") != issuer.ui_client:
            raise AuthError("people sign in through the platform's own app")
        if not claims.get("oid"):
            raise AuthError("the token carries no object id")
        name = claims.get("preferred_username") or claims.get("name") or claims["oid"]
        return Person(id=str(claims["oid"]), name=str(name))
