"""Trust Clerk's pinned issuer and public keys, never user IDs supplied by a browser."""

import re
from hashlib import sha256

import jwt
from fastapi import HTTPException, Request

from app.config import Settings


class Identity:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.mode = settings.auth_mode or "guest"
        if self.mode != "guest":
            self.keys = jwt.PyJWKClient(settings.clerk_issuer + "/.well-known/jwks.json", timeout=5)

    def __call__(self, request: Request) -> str:
        auth = request.headers.get("authorization")
        guest = request.headers.get("x-guest-token", "")
        unauthorized = HTTPException(401, "Please verify your session.")
        if auth is not None:
            # A broken bearer token must never downgrade to guest access.
            if guest or self.mode == "guest" or not auth.startswith("Bearer "):
                raise unauthorized
            token = auth[7:]
            try:
                key = self.keys.get_signing_key_from_jwt(token).key
                claims = jwt.decode(
                    token,
                    key,
                    algorithms=["RS256"],
                    issuer=self.settings.clerk_issuer,
                    leeway=5,
                    options={"require": ["exp", "nbf", "iat", "sub", "iss", "azp", "sid"]},
                )
                if (
                    claims["azp"] not in self.settings.cors_origins
                    or claims.get("sts") == "pending"
                ):
                    raise unauthorized
                return "user:" + sha256(claims["sub"].encode()).hexdigest()
            except jwt.PyJWKClientConnectionError:
                # JWKS network outage is a temporary upstream dependency failure, not bad auth.
                raise HTTPException(
                    503, "Authentication service temporarily unavailable."
                ) from None
            except (jwt.PyJWTError, ValueError, TypeError, AttributeError):
                raise unauthorized from None
        if self.mode == "clerk" or not re.fullmatch("[0-9a-f]{64}", guest):
            raise unauthorized
        # A guest token is a bearer capability, not a human identity. Global spend limits
        # are still needed because clearing browser storage creates another guest.
        return "guest:" + sha256(guest.encode()).hexdigest()
