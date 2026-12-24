"""
Cognito token verification for src/app.py's protected routes.

Two user pools are accepted while Wasla moves to the shared Basira login
(Basira repo, docs/plans/p1-platform-login.md, phase P1c):

- **Legacy** (`distress-model-auth`, this repo's aws/auth-stack.json): the
  dashboard's own LoginForm sends the **ID token**, checked for `aud` = the
  legacy app client id. Configured by COGNITO_USER_POOL_ID / COGNITO_CLIENT_ID.
  Removed once the move is done and the old pool is retired (phase P1e).
- **Shared** (the Basira platform pool): the dashboard signs in on the shared
  login page and sends the **access token**, checked for `token_use` =
  `access`, `client_id` = Wasla's app client in that pool, and membership of
  the `wasla-user` group. Any user of the shared pool can sign in to any of
  its app clients, so the group check is what keeps a Basira user without a
  Wasla role out. Configured by SHARED_COGNITO_USER_POOL_ID /
  SHARED_COGNITO_CLIENT_ID (and SHARED_COGNITO_GROUP, default `wasla-user`).

A token is routed to a pool by its unverified `iss` claim, then fully
verified (signature, issuer, expiry, client) against that pool's JWKS.
jwt.decode validates `exp`/`iat` automatically.
"""
import os

import jwt
from jwt import PyJWKClient
from fastapi import Header, HTTPException

COGNITO_REGION = os.environ.get("AWS_REGION", "ap-south-1")
USER_POOL_ID = os.environ.get("COGNITO_USER_POOL_ID")
CLIENT_ID = os.environ.get("COGNITO_CLIENT_ID")
SHARED_USER_POOL_ID = os.environ.get("SHARED_COGNITO_USER_POOL_ID")
SHARED_CLIENT_ID = os.environ.get("SHARED_COGNITO_CLIENT_ID")
SHARED_GROUP = os.environ.get("SHARED_COGNITO_GROUP") or "wasla-user"

# per-warm-process caches, same pattern as model_loader.py's _cached_model
_cached_jwk_client = None
_cached_shared_jwk_client = None


def _issuer(pool_id: str) -> str:
    return f"https://cognito-idp.{COGNITO_REGION}.amazonaws.com/{pool_id}"


def _jwk_client():
    global _cached_jwk_client
    if _cached_jwk_client is None:
        _cached_jwk_client = PyJWKClient(f"{_issuer(USER_POOL_ID)}/.well-known/jwks.json")
    return _cached_jwk_client


def _shared_jwk_client():
    global _cached_shared_jwk_client
    if _cached_shared_jwk_client is None:
        _cached_shared_jwk_client = PyJWKClient(
            f"{_issuer(SHARED_USER_POOL_ID)}/.well-known/jwks.json"
        )
    return _cached_shared_jwk_client


def _verify_legacy(token: str) -> dict:
    signing_key = _jwk_client().get_signing_key_from_jwt(token)
    return jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        audience=CLIENT_ID,
        issuer=_issuer(USER_POOL_ID),
    )


def _verify_shared(token: str) -> dict:
    signing_key = _shared_jwk_client().get_signing_key_from_jwt(token)
    # Access tokens carry no `aud`; the client is in `client_id`.
    claims = jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        issuer=_issuer(SHARED_USER_POOL_ID),
        options={"verify_aud": False, "require": ["exp", "iat", "iss"]},
    )
    if claims.get("token_use") != "access":
        raise HTTPException(status_code=401, detail="Invalid token: not an access token")
    if claims.get("client_id") != SHARED_CLIENT_ID:
        raise HTTPException(status_code=401, detail="Invalid token: wrong client")
    groups = claims.get("cognito:groups") or []
    if SHARED_GROUP not in groups:
        raise HTTPException(status_code=403, detail="No Wasla access for this account")
    return claims


def require_auth(authorization: str = Header(default=None)) -> dict:
    legacy = bool(USER_POOL_ID and CLIENT_ID)
    shared = bool(SHARED_USER_POOL_ID and SHARED_CLIENT_ID)
    if not legacy and not shared:
        raise HTTPException(status_code=503, detail="Auth not configured")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = authorization.removeprefix("Bearer ")
    try:
        iss = jwt.decode(token, options={"verify_signature": False}).get("iss")
        if shared and iss == _issuer(SHARED_USER_POOL_ID):
            return _verify_shared(token)
        if legacy and iss == _issuer(USER_POOL_ID):
            return _verify_legacy(token)
        raise HTTPException(status_code=401, detail="Invalid token: unknown issuer")
    except jwt.PyJWTError as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {e}")
