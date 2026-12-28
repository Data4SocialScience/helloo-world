"""Who the parent is, on every request (founder record 17; api/openapi.yaml,
`bearerAuth`).

`TokenVerifier` checks Supabase's access token against the project's public
keys, with no call to Supabase for each request. It keeps the subject and how
the sign-in was made; the email claim is read for the Gmail rule (decision C)
and then dropped. Nothing here logs a token, a claim or an email (SR-21).

`app.auth.family` turns a verified subject into the family it may use. It is
the only place that builds a `FamilyScope` for a request.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

import httpx
import jwt
from jwt.algorithms import ECAlgorithm

from app.core.log import log_event

__all__ = [
    "Identity",
    "NotSignedIn",
    "SignInUnavailable",
    "TokenVerifier",
    "fetch_json",
]

ALGORITHM = "ES256"
AUDIENCE = "authenticated"
JWKS_PATH = "/.well-known/jwks.json"

REFRESH_AFTER_S = 600.0
# Least time between refreshes forced by an unknown key id, and between
# retries while the key endpoint is failing and cached keys still serve.
MIN_REFRESH_INTERVAL_S = 30.0
FETCH_TIMEOUT_S = 5.0
# Longest a request waits for another request's key fetch before it is
# answered 503 sign_in_unavailable (review m1).
KEY_WAIT_S = FETCH_TIMEOUT_S + 1.0
# Allowance for the two clocks differing, on `iat` and `exp`.
CLOCK_SKEW_S = 10

# The `amr` rule (contract `bearerAuth`).
APPROVED_METHODS = frozenset({"otp", "email/signup", "oauth"})
IGNORED_METHODS = frozenset({"token_refresh"})
GOOGLE_DOMAINS = frozenset({"gmail.com", "googlemail.com"})

Reason = Literal["session_expired", "sign_in_method_not_allowed", "use_email_code"]
Method = Literal["email_code", "google"]
Fetch = Callable[[str], Any]


class NotSignedIn(Exception):
    """The token is refused. The reason is fixed and holds no data."""

    def __init__(self, reason: Reason = "session_expired") -> None:
        super().__init__(reason)
        self.reason: Reason = reason


class SignInUnavailable(Exception):
    """The token could not be checked: no signing key, and none can be fetched."""


@dataclass(frozen=True, slots=True)
class Identity:
    """A verified sign-in: Supabase's user ID and the method. No email."""

    subject: UUID
    method: Method


def fetch_json(url: str) -> Any:
    """The production key fetch. No redirects and no proxy or netrc settings
    from the environment: the address is the configured one or nothing."""
    response = httpx.get(url, timeout=FETCH_TIMEOUT_S, follow_redirects=False, trust_env=False)
    response.raise_for_status()
    return response.json()


def _public_keys(document: Any) -> dict[str, Any]:
    """The usable signing keys of a key set, by key id. Only public EC P-256
    signing keys count; anything else is ignored. No usable key is an error."""
    if not isinstance(document, Mapping) or not isinstance(document.get("keys"), list):
        raise ValueError("not a key set")
    keys: dict[str, Any] = {}
    for entry in document["keys"]:
        if not (
            isinstance(entry, Mapping)
            and entry.get("kty") == "EC"
            and entry.get("crv") == "P-256"
            and entry.get("use") in (None, "sig")
            and entry.get("alg") in (None, ALGORITHM)
            and "d" not in entry
            and isinstance(entry.get("kid"), str)
        ):
            continue
        try:
            keys[entry["kid"]] = ECAlgorithm.from_jwk(dict(entry))
        except (jwt.PyJWTError, ValueError, TypeError, KeyError):
            continue
    if not keys:
        raise ValueError("no usable signing key")
    return keys


class _KeyCache:
    """The project's signing keys, refreshed every ten minutes. The last good
    keys are kept when a refresh fails. One refresh runs at a time, and the
    requests that waited for it use its result instead of fetching again, so
    an outage costs one fetch, not one per waiting request (review m1)."""

    def __init__(self, url: str, fetch: Fetch, clock: Callable[[], float]) -> None:
        self._url = url
        self._fetch = fetch
        self._clock = clock
        self._lock = threading.Lock()
        self._keys: dict[str, Any] = {}
        self._fetched_at = 0.0
        self._failed_at: float | None = None  # set while the latest fetch failed
        self._forced_at: float | None = None
        self._attempts = 0  # fetches ended; read to see if one ran meanwhile

    def get(self, kid: str) -> Any:
        """The key with this id. Raises NotSignedIn if the project has none,
        or SignInUnavailable if that cannot be known."""
        key = self._keys.get(kid)
        if key is not None and self._clock() - self._fetched_at < REFRESH_AFTER_S:
            return key
        attempts = self._attempts
        if key is not None:
            # A request whose key is cached never waits for another's refresh.
            if not self._lock.acquire(blocking=False):
                return key
        elif not self._lock.acquire(timeout=KEY_WAIT_S):
            raise SignInUnavailable()
        try:
            return self._get_locked(kid, fetched=self._attempts != attempts)
        finally:
            self._lock.release()

    def _get_locked(self, kid: str, *, fetched: bool) -> Any:
        """`fetched`: a fetch ran while this request waited; its result is
        the freshest there is, so no second fetch is made."""
        now = self._clock()
        stale = not self._keys or now - self._fetched_at >= REFRESH_AFTER_S
        backing_off = (
            bool(self._keys)
            and self._failed_at is not None
            and now - self._failed_at < MIN_REFRESH_INTERVAL_S
        )
        if stale and not backing_off and not fetched:
            self._refresh()
            fetched = True
        if kid not in self._keys and not fetched:
            if self._forced_at is None or now - self._forced_at >= MIN_REFRESH_INTERVAL_S:
                self._forced_at = now
                self._refresh()
        key = self._keys.get(kid)
        if key is not None:
            return key
        if self._failed_at is not None:
            raise SignInUnavailable()
        raise NotSignedIn()

    def _refresh(self) -> None:
        try:
            keys = _public_keys(self._fetch(self._url))
        except Exception as error:  # noqa: BLE001 - any failure keeps the last good keys
            self._failed_at = self._clock()
            log_event("jwks_refresh_failed", "error", exception=type(error).__name__)
            return
        else:
            self._keys = keys
            self._fetched_at = self._clock()
            self._failed_at = None
        finally:
            # Counted once the fetch has ended, so a request that waited
            # through it sees the change and uses its result.
            self._attempts += 1


def _method(claims: Mapping[str, Any]) -> Method:
    """The `amr` rule, judged as a whole, then the Gmail rule for Google."""
    amr = claims.get("amr")
    if not isinstance(amr, list):
        raise NotSignedIn("sign_in_method_not_allowed")
    methods: set[str] = set()
    for item in amr:
        name = item.get("method") if isinstance(item, Mapping) else None
        if not isinstance(name, str) or name not in APPROVED_METHODS | IGNORED_METHODS:
            raise NotSignedIn("sign_in_method_not_allowed")
        methods.add(name)
    methods -= IGNORED_METHODS
    if not methods:
        raise NotSignedIn("sign_in_method_not_allowed")
    if "oauth" not in methods:
        return "email_code"
    email = claims.get("email")
    if isinstance(email, str) and email.isascii():
        local, at, domain = email.lower().rpartition("@")
        if local and at and domain in GOOGLE_DOMAINS:
            return "google"
    raise NotSignedIn("use_email_code")


def _identity(claims: Mapping[str, Any]) -> Identity:
    subject = claims.get("sub")
    session_id = claims.get("session_id")
    if not (
        claims.get("aud") == AUDIENCE
        and claims.get("role") == "authenticated"
        and claims.get("is_anonymous") is False
        and isinstance(session_id, str)
        and session_id
        and isinstance(subject, str)
    ):
        raise NotSignedIn()
    try:
        user = UUID(subject)
    except ValueError:
        raise NotSignedIn() from None
    if str(user) != subject.lower() or user.int == 0:
        raise NotSignedIn()
    return Identity(subject=user, method=_method(claims))


class TokenVerifier:
    """Checks access tokens for one Supabase project.

    `fetch(url)` returns the parsed key set; `clock()` is a monotonic time in
    seconds, used only to age the cached keys.
    """

    def __init__(self, supabase_url: str, *, fetch: Fetch, clock: Callable[[], float]) -> None:
        self._issuer = supabase_url.rstrip("/") + "/auth/v1"
        self._keys = _KeyCache(self._issuer + JWKS_PATH, fetch, clock)

    def verify(self, token: str) -> Identity:
        """The verified identity, or NotSignedIn or SignInUnavailable."""
        try:
            header = jwt.get_unverified_header(token)
        except (jwt.PyJWTError, ValueError, TypeError, RecursionError):
            raise NotSignedIn() from None
        kid = header.get("kid")
        # Refused before any key is looked up: only the one algorithm.
        if header.get("alg") != ALGORITHM or not isinstance(kid, str) or not kid:
            raise NotSignedIn()
        key = self._keys.get(kid)
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=[ALGORITHM],
                audience=AUDIENCE,
                issuer=self._issuer,
                leeway=CLOCK_SKEW_S,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except (jwt.PyJWTError, ValueError, TypeError, OverflowError, RecursionError):
            raise NotSignedIn() from None
        return _identity(claims)
