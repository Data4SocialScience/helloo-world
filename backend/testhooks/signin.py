"""Test-only fake sign-in (T3 PR 2; IR-04). Never packaged into the production wheel.

Makes access tokens shaped like Supabase's, signed with a synthetic ES256
key, and serves that key's public key set. Tests, and the frontend's browser
run against a test-build API, can then sign in with no Supabase project,
account, email or real key.

The key is derived from a public constant, so it proves nothing on its own. A
test build trusts it only because its `SUPABASE_URL` points at the loopback
key server below (`serve`). A production API is configured with the
project's own address and never fetches this key set.
`scripts/check_prod_build.py` fails if the key's id or seed appears in the
production build.

Command line (prints only the requested output):

    python -m testhooks.signin serve --port 55480
        Serves the key set at
        http://127.0.0.1:55480/auth/v1/.well-known/jwks.json until stopped.
        Loopback addresses only.

    python -m testhooks.signin token --supabase-url http://127.0.0.1:55480 \
        --user parent-a [--method email_code|google] [--email ADDRESS] \
        [--lifetime SECONDS]
        Prints one signed-in access token for a synthetic parent. The same
        user name always gives the same subject, so a later token signs the
        same parent in again; each token has a new session id. Default
        addresses are synthetic: <user>@example.test for the email code,
        parvarish-synthetic-<user>@gmail.com for Google.

    python -m testhooks.signin keys
        Prints the public key set as JSON.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import sys
import time
from collections.abc import Mapping, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Literal
from uuid import UUID, uuid4, uuid5

import jwt
from cryptography.hazmat.primitives.asymmetric import ec

Method = Literal["email_code", "google"]

TEST_KEY_ID = "parvarish-test-signing-key-1"
# The private key is derived from this public text. Never trusted outside a
# test build (module docstring).
TEST_KEY_SEED = b"parvarish synthetic test signing key, never trusted outside test builds:"
JWKS_PATH = "/auth/v1/.well-known/jwks.json"
AUDIENCE = "authenticated"
LIFETIME_S = 900  # Supabase's access-token expiry for the pilot (decision A)
AMR_METHOD: dict[str, str] = {"email_code": "otp", "google": "oauth"}
DEFAULT_EMAIL: dict[str, str] = {
    "email_code": "parvarish-synthetic@example.test",
    "google": "parvarish-synthetic@gmail.com",
}
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
_USER_NAMESPACE = UUID("5d0c3f0e-3a51-4c35-9a52-6f1f7c0b7e01")
_P256_ORDER = int("FFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551", 16)


def private_key(label: str = "default") -> ec.EllipticCurvePrivateKey:
    """A synthetic P-256 key. The default label is the test key; any other
    label gives a different key, for wrong-signature and rotation tests."""
    digest = hashlib.sha256(TEST_KEY_SEED + label.encode("utf-8")).digest()
    value = int.from_bytes(digest, "big") % (_P256_ORDER - 1) + 1
    return ec.derive_private_key(value, ec.SECP256R1())


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def public_jwk(
    key: ec.EllipticCurvePrivateKey | None = None, kid: str = TEST_KEY_ID
) -> dict[str, Any]:
    """The public half of `key` as a JWK, as Supabase publishes its keys."""
    numbers = (key or private_key()).public_key().public_numbers()
    return {
        "kty": "EC",
        "crv": "P-256",
        "x": _b64url(numbers.x.to_bytes(32, "big")),
        "y": _b64url(numbers.y.to_bytes(32, "big")),
        "kid": kid,
        "alg": "ES256",
        "use": "sig",
        "key_ops": ["verify"],
    }


def key_set(*jwks: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """A key set document. With no argument, the test key alone."""
    return {"keys": [dict(k) for k in jwks] or [public_jwk()]}


def issuer(supabase_url: str) -> str:
    return supabase_url.rstrip("/") + "/auth/v1"


def subject_for(user: str) -> UUID:
    """The same synthetic user name always gives the same subject."""
    return uuid5(_USER_NAMESPACE, user)


def amr_entry(method: str, timestamp: int | None = None) -> dict[str, Any]:
    return {"method": method, "timestamp": int(time.time()) if timestamp is None else timestamp}


def claims(
    *,
    supabase_url: str,
    subject: UUID | str | None = None,
    method: Method = "email_code",
    email: str | None = None,
    session_id: UUID | str | None = None,
    amr: Sequence[Mapping[str, Any]] | None = None,
    now: int | None = None,
    lifetime_s: int = LIFETIME_S,
) -> dict[str, Any]:
    """The claims of a Supabase access token for a signed-in parent."""
    issued = int(time.time()) if now is None else now
    provider = "google" if method == "google" else "email"
    entries = [dict(e) for e in amr] if amr is not None else [amr_entry(AMR_METHOD[method], issued)]
    return {
        "iss": issuer(supabase_url),
        "aud": AUDIENCE,
        "exp": issued + lifetime_s,
        "iat": issued,
        "sub": str(subject or uuid4()),
        "email": DEFAULT_EMAIL[method] if email is None else email,
        "phone": "",
        "app_metadata": {"provider": provider, "providers": [provider]},
        "user_metadata": {},
        "role": "authenticated",
        "aal": "aal1",
        "amr": entries,
        "session_id": str(session_id or uuid4()),
        "is_anonymous": False,
    }


def sign(
    payload: Mapping[str, Any],
    *,
    key: ec.EllipticCurvePrivateKey | None = None,
    kid: str | None = TEST_KEY_ID,
    algorithm: str = "ES256",
) -> str:
    """Sign `payload` as Supabase does: ES256 with the key id in the header.
    `kid=None` leaves the key id out."""
    headers = {"kid": kid} if kid is not None else None
    return jwt.encode(dict(payload), key or private_key(), algorithm=algorithm, headers=headers)


def _segment(value: Mapping[str, Any]) -> str:
    return _b64url(json.dumps(dict(value), separators=(",", ":")).encode("utf-8"))


def unsigned(payload: Mapping[str, Any], kid: str = TEST_KEY_ID) -> str:
    """A token with `alg: none` and no signature, as an attacker would send."""
    return f"{_segment({'alg': 'none', 'typ': 'JWT', 'kid': kid})}.{_segment(payload)}."


def hmac_signed(payload: Mapping[str, Any], secret: bytes, kid: str = TEST_KEY_ID) -> str:
    """A token signed with HS256 and `secret`, for example the public key's
    own bytes (the algorithm-confusion attack)."""
    signing_input = f"{_segment({'alg': 'HS256', 'typ': 'JWT', 'kid': kid})}.{_segment(payload)}"
    digest = hmac.new(secret, signing_input.encode("ascii"), hashlib.sha256).digest()
    return f"{signing_input}.{_b64url(digest)}"


def make_token(
    *,
    supabase_url: str,
    user: str,
    method: Method = "email_code",
    email: str | None = None,
    lifetime_s: int = LIFETIME_S,
) -> str:
    """A signed-in token for a synthetic parent: same user, same subject."""
    if email is None:
        email = (
            f"parvarish-synthetic-{user}@gmail.com"
            if method == "google"
            else f"{user}@example.test"
        )
    return sign(
        claims(
            supabase_url=supabase_url,
            subject=subject_for(user),
            method=method,
            email=email,
            lifetime_s=lifetime_s,
        )
    )


class _KeySetHandler(BaseHTTPRequestHandler):
    body = json.dumps(key_set()).encode("utf-8")

    def do_GET(self) -> None:
        if self.path != JWKS_PATH:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, format: str, *args: Any) -> None:
        return None


def serve(host: str, port: int) -> None:
    if host not in LOOPBACK:
        raise SystemExit("serve: loopback addresses only")
    with ThreadingHTTPServer((host, port), _KeySetHandler) as server:
        server.serve_forever()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m testhooks.signin")
    commands = parser.add_subparsers(dest="command", required=True)
    serving = commands.add_parser("serve", help="serve the test key set on loopback")
    serving.add_argument("--host", default="127.0.0.1")
    serving.add_argument("--port", type=int, required=True)
    token = commands.add_parser("token", help="print a signed-in token")
    token.add_argument("--supabase-url", required=True)
    token.add_argument("--user", required=True)
    token.add_argument("--method", choices=sorted(AMR_METHOD), default="email_code")
    token.add_argument("--email")
    token.add_argument("--lifetime", type=int, default=LIFETIME_S)
    commands.add_parser("keys", help="print the public key set")
    args = parser.parse_args(argv)

    if args.command == "serve":
        serve(args.host, args.port)
        return 0
    if args.command == "token":
        print(
            make_token(
                supabase_url=args.supabase_url,
                user=args.user,
                method=args.method,
                email=args.email,
                lifetime_s=args.lifetime,
            )
        )
        return 0
    print(json.dumps(key_set()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
