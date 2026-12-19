"""Verify externally issued access tokens and assign local archive permissions."""
from dataclasses import dataclass
from urllib.parse import urlsplit

import jwt


ROLES = frozenset(("viewer", "researcher", "reviewer", "administrator"))


@dataclass(frozen=True)
class Principal:
    subject: str
    role: str


class AccessTokens:
    def __init__(self, issuer, audience, jwks_url, subjects):
        for url in (issuer, jwks_url):
            parsed = urlsplit(url)
            if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                    or parsed.password or parsed.query or parsed.fragment):
                raise ValueError("Configure HTTPS issuer and JWKS URLs")
        if not audience or not audience.strip():
            raise ValueError("Configure a dedicated API audience")
        if not isinstance(subjects, dict) or any(
                not isinstance(subject, str) or not subject.strip() or len(subject) > 256
                or not isinstance(role, str) or role not in ROLES
                for subject, role in subjects.items()):
            raise ValueError("Configure a mapping from token subjects to archive roles")
        self.issuer, self.audience = issuer, audience
        self.subjects = dict(subjects)
        self.keys = jwt.PyJWKClient(jwks_url, timeout=3, lifespan=300)

    def verify(self, token):
        header = jwt.get_unverified_header(token)
        if (header.get("alg") != "RS256" or not isinstance(header.get("kid"), str)
                or not 1 <= len(header["kid"]) <= 128):
            raise jwt.InvalidTokenError("Unsupported token header")
        if any(key in header for key in ("jku", "jwk", "x5u", "crit")):
            raise jwt.InvalidTokenError("Unsupported key or token directives")
        required = {"require": ["exp", "iss", "aud", "sub"]}
        # Reject obviously invalid claims before attempting a remote key lookup.
        # These unsigned claims are never used to grant access.
        jwt.decode(token, issuer=self.issuer, audience=self.audience,
                   options={**required, "verify_signature": False, "verify_exp": True,
                            "verify_iss": True, "verify_aud": True, "verify_sub": True})
        key = self.keys.get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=["RS256"], issuer=self.issuer,
                            audience=self.audience, options=required)
        subject = claims["sub"]
        if not isinstance(subject, str) or not subject.strip() or len(subject) > 256:
            raise jwt.InvalidTokenError("Invalid subject")
        return Principal(subject, self.subjects.get(subject, ""))
