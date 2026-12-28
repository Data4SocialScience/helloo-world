"""T3 PR 2: who the parent is, on every request (founder record 17; contract
`bearerAuth`; schema.md "Sign-in identity" and "Sign-in tests T3 PR 2 must
write"; decisions A, C, D).

Guarantees, in this file's order:
1. Token checks: an ES256 signature against the project's key set, the
   issuer, audience `authenticated`, expiry, `role` authenticated,
   `is_anonymous` false, a UUID `sub` and a `session_id`. Any failure of the
   token itself is 401 `not_signed_in`, reason `session_expired`.
2. The `amr` rule, judged as a whole: every case in schema.md.
3. The key set: cached; an unknown key id causes exactly one refresh; the last
   good keys are kept when the key endpoint is down; no matching key and no
   endpoint is 503 `sign_in_unavailable`, never 401. Forced refreshes and
   retries of a failing endpoint are at least 30 s apart; requests waiting
   during one fetch share it, and the wait is bounded; only public P-256
   signing keys count; the fetch follows no redirect and no proxy setting.
4. The HTTP answers: 401 and 503 kept apart, checked before any body or
   database work; the database down is 503 `storage_unavailable`; a body
   over 16 KiB is refused unread; the health check runs on the event loop.
5. Only `app/auth/` builds a FamilyScope, and the family lookup receives the
   verified subject only.
6. The shared fake sign-in (testhooks/signin.py) signs tokens the test-build
   API accepts, from Python and from its command.
7. Accounts (database): the session before and after the family exists; 201
   then 200 with nothing changed; one family per subject under a race; the
   email code and Google for one Gmail address reach one family.
8. Logs: no email, token, submitted value or database error detail in any
   log line (SR-21).

Sections 1 to 6 and 8's first half run without a database. Synthetic data only.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest

from testhooks import signin
from tests.support import BACKEND, AppProcess, base_env, free_port, port_open
from tests.t3_support import (
    CANARY,
    CANARY_EMAIL,
    CANARY_GMAIL,
    ENDPOINTS,
    JWKS_URL,
    SUPABASE_URL,
    Clock,
    Keys,
    Parent,
    Sentinel,
    Untouchable,
    admin_rows,
    assert_error,
    assert_schema,
    bearer,
    call,
    client,
    database,
    family_of,
    lock_waiters,
    service_login,
    token,
    unreachable,
    verifier,
    wait_until,
)
from tests.t3_support import (
    settings as t3_settings,
)

NOW = int(time.time())


def entry(method: str, age_s: int = 0) -> dict[str, Any]:
    return {"method": method, "timestamp": NOW - age_s}


def amr_token(
    amr: Any, email: str | None = "parent@example.test", method: str = "email_code"
) -> str:
    payload = signin.claims(supabase_url=SUPABASE_URL, method=method)  # type: ignore[arg-type]
    if amr is ...:
        payload.pop("amr")
    else:
        payload["amr"] = amr
    if email is ...:
        payload.pop("email")
    else:
        payload["email"] = email
    return signin.sign(payload)


def refused(token_text: str, keys: Keys | None = None) -> str:
    """The reason the verifier gives for refusing a token."""
    from app.auth import NotSignedIn

    with pytest.raises(NotSignedIn) as caught:
        verifier(keys or Keys()).verify(token_text)
    return str(caught.value.reason)


def accepted(token_text: str, keys: Keys | None = None) -> Any:
    return verifier(keys or Keys()).verify(token_text)


# --- 1. Token checks ---------------------------------------------------------


def test_T3_valid_token_gives_the_verified_subject_and_no_email() -> None:
    subject = uuid4()
    identity = accepted(token(sub=str(subject), email=CANARY_EMAIL))
    assert identity.subject == subject and type(identity.subject) is UUID
    # The email claim is read for the Gmail check only (decision C).
    assert CANARY not in repr(identity)
    assert CANARY not in repr(getattr(identity, "__dict__", ""))


CLAIM_FAILURES: list[tuple[str, dict[str, Any]]] = [
    ("wrong-issuer", {"iss": "https://other-project.example.test/auth/v1"}),
    ("issuer-without-path", {"iss": SUPABASE_URL}),
    ("no-issuer", {"iss": ...}),
    ("audience-anon", {"aud": "anon"}),
    ("audience-other", {"aud": "other"}),
    ("no-audience", {"aud": ...}),
    ("expired", {"exp": NOW - 60}),
    ("long-expired", {"exp": NOW - 3600, "iat": NOW - 4500}),
    ("no-expiry", {"exp": ...}),
    ("role-anon", {"role": "anon"}),
    ("role-service", {"role": "service_role"}),
    ("no-role", {"role": ...}),
    ("anonymous", {"is_anonymous": True}),
    ("anonymous-text", {"is_anonymous": "false"}),
    ("no-anonymous-flag", {"is_anonymous": ...}),
    ("subject-not-uuid", {"sub": "parent-1"}),
    ("subject-empty", {"sub": ""}),
    ("subject-nil", {"sub": "00000000-0000-0000-0000-000000000000"}),
    ("no-subject", {"sub": ...}),
    ("no-session-id", {"session_id": ...}),
    ("session-id-empty", {"session_id": ""}),
    ("session-id-null", {"session_id": None}),
]


@pytest.mark.parametrize(
    "overrides", [o for _, o in CLAIM_FAILURES], ids=[n for n, _ in CLAIM_FAILURES]
)
def test_T3_token_claim_failures_are_session_expired(overrides: dict[str, Any]) -> None:
    assert refused(token(**overrides)) == "session_expired"


def _signed_payload() -> dict[str, Any]:
    return signin.claims(supabase_url=SUPABASE_URL)


SIGNATURE_FAILURES: list[tuple[str, Any]] = [
    # Same key id, another key: the signature does not verify.
    ("other-key", lambda: signin.sign(_signed_payload(), key=signin.private_key("attacker"))),
    ("alg-none", lambda: signin.unsigned(_signed_payload())),
    (
        # Algorithm confusion: HS256 keyed with the published public key.
        "hs256-public-key",
        lambda: signin.hmac_signed(
            _signed_payload(), json.dumps(signin.public_jwk(), sort_keys=True).encode()
        ),
    ),
    (
        "hs256-public-x",
        lambda: signin.hmac_signed(_signed_payload(), signin.public_jwk()["x"].encode()),
    ),
    ("no-key-id", lambda: signin.sign(_signed_payload(), kid=None)),
    ("not-a-token", lambda: "not-a-token"),
    ("empty", lambda: ""),
    ("three-garbage-parts", lambda: "a.b.c"),
]


@pytest.mark.parametrize(
    "make", [m for _, m in SIGNATURE_FAILURES], ids=[n for n, _ in SIGNATURE_FAILURES]
)
def test_T3_bad_signatures_and_malformed_tokens_are_session_expired(make: Any) -> None:
    assert refused(make()) == "session_expired"


def test_T3_tampered_payload_is_refused() -> None:
    good = token()
    header, _, signature = good.split(".")
    forged = signin.claims(supabase_url=SUPABASE_URL, subject=uuid4())
    payload = signin.unsigned(forged).split(".")[1]
    assert refused(f"{header}.{payload}.{signature}") == "session_expired"


def test_T3_symmetric_key_in_the_key_set_is_never_used() -> None:
    """A key set entry that is not an EC P-256 signing key is ignored, so a
    token signed with a shared secret is refused even if its id matches."""
    secret = b"synthetic-shared-secret-for-tests-only-0001"
    import base64

    oct_key = {
        "kty": "oct",
        "kid": "shared",
        "alg": "HS256",
        "k": base64.urlsafe_b64encode(secret).rstrip(b"=").decode(),
    }
    keys = Keys(signin.key_set(signin.public_jwk(), oct_key))
    assert refused(signin.hmac_signed(_signed_payload(), secret, kid="shared"), keys) == (
        "session_expired"
    )


def test_T3_renewed_token_for_the_same_session_is_accepted() -> None:
    """Fifteen minutes later the browser has a renewed token: new times, the
    same session and the same `amr` (Supabase records nothing on renewal)."""
    now = int(time.time())
    subject, session = uuid4(), uuid4()
    first = signin.claims(
        supabase_url=SUPABASE_URL, subject=subject, session_id=session, now=now - 960
    )
    renewed = dict(first, iat=now, exp=now + 900)
    keys = Keys()
    assert refused(signin.sign(first), keys) == "session_expired"
    assert accepted(signin.sign(renewed), keys).subject == subject


def test_T3_clock_difference_allowance_is_ten_seconds() -> None:
    """A token expired a few seconds ago is still accepted (the two clocks may
    differ); one expired well past the allowance is refused. Review m3."""
    assert accepted(token(exp=int(time.time()) - 5)).subject
    assert refused(token(exp=int(time.time()) - 20)) == "session_expired"


# --- 2. The amr rule ---------------------------------------------------------

GMAIL = "parvarish-synthetic-0001@gmail.com"
GOOGLEMAIL = "parvarish-synthetic-0002@googlemail.com"
OTHER = "parent-0003@example.test"

ACCEPTED: list[tuple[str, Any, str]] = [
    ("otp-first-sign-in-new-address", [entry("otp")], "new-parent-0004@example.test"),
    ("otp-returning-address", [entry("otp")], OTHER),
    ("email-signup", [entry("email/signup")], OTHER),
    ("oauth-gmail", [entry("oauth")], GMAIL),
    ("oauth-googlemail", [entry("oauth")], GOOGLEMAIL),
    ("oauth-gmail-capitals", [entry("oauth")], "Parvarish-Synthetic-0005@GMail.COM"),
    ("otp-refresh-newer", [entry("token_refresh"), entry("otp", 900)], OTHER),
    ("otp-refresh-older", [entry("otp"), entry("token_refresh", 900)], OTHER),
    ("signup-refresh-newer", [entry("token_refresh"), entry("email/signup", 900)], OTHER),
    ("signup-refresh-older", [entry("email/signup"), entry("token_refresh", 900)], OTHER),
    ("oauth-refresh-newer", [entry("token_refresh"), entry("oauth", 900)], GMAIL),
    ("oauth-refresh-older", [entry("oauth"), entry("token_refresh", 900)], GMAIL),
    ("otp-and-oauth-gmail", [entry("otp"), entry("oauth", 900)], GMAIL),
]


@pytest.mark.parametrize(
    "amr, email", [(a, e) for _, a, e in ACCEPTED], ids=[n for n, _, _ in ACCEPTED]
)
def test_T3_amr_accepted(amr: Any, email: str) -> None:
    accepted(amr_token(amr, email))


REFUSED_METHODS = [
    "password",
    "magiclink",
    "recovery",
    "invite",
    "email_change",
    "sso/saml",
    "totp",
    "mfa/totp",
    "mfa/phone",
    "mfa/webauthn",
    "passkey",
    "anonymous",
    "web3",
    "oauth_provider/authorization_code",
    "phone",
    "unknown-method",
    "OTP",
    "",
]

NOT_ALLOWED: list[tuple[str, Any]] = [
    ("no-amr", ...),
    ("amr-null", None),
    ("amr-empty", []),
    ("only-token-refresh", [entry("token_refresh")]),
    ("two-token-refresh", [entry("token_refresh"), entry("token_refresh", 900)]),
    ("password-then-otp", [entry("password"), entry("otp", 900)]),
    ("otp-then-password", [entry("otp"), entry("password", 900)]),
    ("otp-then-totp", [entry("totp"), entry("otp", 900)]),
    ("entry-without-method", [{"timestamp": NOW}]),
    ("entry-method-null", [{"method": None, "timestamp": NOW}]),
    ("entry-as-text", ["otp"]),
    ("entry-without-method-beside-otp", [entry("otp"), {"timestamp": NOW}]),
    ("amr-as-text", "otp"),
    ("amr-as-object", {"method": "otp"}),
    *[(f"only-{m or 'blank'}", [entry(m)]) for m in REFUSED_METHODS],
]


@pytest.mark.parametrize("amr", [a for _, a in NOT_ALLOWED], ids=[n for n, _ in NOT_ALLOWED])
def test_T3_amr_refused_sign_in_method_not_allowed(amr: Any) -> None:
    assert refused(amr_token(amr, OTHER)) == "sign_in_method_not_allowed"


@pytest.mark.parametrize(
    "amr", [a for _, a in NOT_ALLOWED[:8]], ids=[n for n, _ in NOT_ALLOWED[:8]]
)
def test_T3_amr_refused_also_with_a_gmail_address(amr: Any) -> None:
    assert refused(amr_token(amr, GMAIL)) == "sign_in_method_not_allowed"


USE_EMAIL_CODE: list[tuple[str, Any, Any]] = [
    ("oauth-other-domain", [entry("oauth")], OTHER),
    ("oauth-gmail-lookalike-suffix", [entry("oauth")], "parent@gmail.com.example.test"),
    ("oauth-gmail-lookalike-prefix", [entry("oauth")], "parent@notgmail.com"),
    ("oauth-gmail-subdomain", [entry("oauth")], "parent@mail.gmail.com"),
    ("oauth-with-otp-beside", [entry("oauth"), entry("otp", 900)], OTHER),
    ("otp-with-oauth-beside", [entry("otp"), entry("oauth", 900)], OTHER),
    ("oauth-refreshed", [entry("token_refresh"), entry("oauth", 900)], OTHER),
    ("oauth-no-email", [entry("oauth")], ...),
    ("oauth-email-null", [entry("oauth")], None),
    ("oauth-email-empty", [entry("oauth")], ""),
]


@pytest.mark.parametrize(
    "amr, email", [(a, e) for _, a, e in USE_EMAIL_CODE], ids=[n for n, _, _ in USE_EMAIL_CODE]
)
def test_T3_oauth_without_gmail_is_use_email_code(amr: Any, email: Any) -> None:
    assert refused(amr_token(amr, email, method="google")) == "use_email_code"


# --- 3. The key set ----------------------------------------------------------


def _two_key_set() -> dict[str, Any]:
    return signin.key_set(
        signin.public_jwk(), signin.public_jwk(signin.private_key("next"), "next-key")
    )


def _next_key_token() -> str:
    return signin.sign(_signed_payload(), key=signin.private_key("next"), kid="next-key")


def test_T3_key_set_fetched_once_from_the_project_address() -> None:
    keys, clock = Keys(), Clock()
    check = verifier(keys, clock)
    for _ in range(3):
        check.verify(token())
        clock.advance(60)
    assert keys.calls == [JWKS_URL]


def test_T3_unknown_key_id_causes_exactly_one_refresh_then_401() -> None:
    keys = Keys()
    check = verifier(keys)
    check.verify(token())
    assert len(keys.calls) == 1
    from app.auth import NotSignedIn

    with pytest.raises(NotSignedIn) as caught:
        check.verify(_next_key_token())
    assert caught.value.reason == "session_expired"
    assert len(keys.calls) == 2


def test_T3_rotated_key_accepted_after_exactly_one_refresh() -> None:
    keys = Keys()
    check = verifier(keys)
    check.verify(token())
    keys.document = _two_key_set()  # Supabase publishes the next key
    assert check.verify(_next_key_token()).subject
    assert len(keys.calls) == 2
    check.verify(_next_key_token())
    check.verify(token())
    assert len(keys.calls) == 2


def test_T3_keys_refreshed_after_ten_minutes_not_before() -> None:
    keys, clock = Keys(), Clock()
    check = verifier(keys, clock)
    check.verify(token())
    clock.advance(599)
    check.verify(token())
    assert len(keys.calls) == 1
    clock.advance(2)
    check.verify(token())
    assert len(keys.calls) == 2


def test_T3_last_good_keys_kept_when_the_endpoint_is_down(
    capsys: pytest.CaptureFixture[str],
) -> None:
    keys, clock = Keys(), Clock()
    check = verifier(keys, clock)
    check.verify(token())
    keys.down = True
    clock.advance(601)
    capsys.readouterr()
    assert check.verify(token()).subject
    assert len(keys.calls) == 2
    lines = capsys.readouterr().err.splitlines()
    codes = [json.loads(line).get("code") for line in lines if line.startswith("{")]
    assert "jwks_refresh_failed" in codes


def test_T3_no_cached_key_and_endpoint_down_is_unavailable() -> None:
    from app.auth import SignInUnavailable

    keys = Keys()
    keys.down = True
    with pytest.raises(SignInUnavailable):
        verifier(keys).verify(token())


def test_T3_unknown_key_id_with_endpoint_down_is_unavailable_not_401() -> None:
    """Contract SignInUnavailable: no cached key matches and the keys cannot
    be fetched. Not the parent's fault, so never `not_signed_in`."""
    from app.auth import SignInUnavailable

    keys = Keys()
    check = verifier(keys)
    check.verify(token())
    keys.down = True
    with pytest.raises(SignInUnavailable):
        check.verify(_next_key_token())


@pytest.mark.parametrize(
    "document",
    [{}, {"keys": "none"}, {"keys": [{"kty": "EC"}]}, ["not", "an", "object"]],
    ids=["no-keys", "keys-not-a-list", "incomplete-key", "not-an-object"],
)
def test_T3_malformed_key_set_without_cache_is_unavailable(document: Any) -> None:
    from app.auth import SignInUnavailable

    with pytest.raises(SignInUnavailable):
        verifier(Keys(document)).verify(token())


def test_T3_endpoint_recovers_after_being_down() -> None:
    from app.auth import SignInUnavailable

    keys = Keys()
    keys.down = True
    check = verifier(keys)
    with pytest.raises(SignInUnavailable):
        check.verify(token())
    keys.down = False
    assert check.verify(token()).subject


def _unknown_kid_token(kid: str) -> str:
    return signin.sign(_signed_payload(), kid=kid)


def test_T3_unknown_key_ids_force_at_most_one_refresh_per_30_seconds() -> None:
    """Review M1: a request with a made-up key id must not make the API fetch
    Supabase's keys each time. Forced refreshes are at least 30 s apart."""
    from app.auth import NotSignedIn

    keys, clock = Keys(), Clock()
    check = verifier(keys, clock)
    check.verify(token())
    assert len(keys.calls) == 1
    with pytest.raises(NotSignedIn):
        check.verify(_unknown_kid_token("made-up-1"))
    assert len(keys.calls) == 2
    clock.advance(29)
    with pytest.raises(NotSignedIn):
        check.verify(_unknown_kid_token("made-up-2"))
    assert len(keys.calls) == 2, "a second unknown key id inside 30 s fetched again"
    clock.advance(1)
    with pytest.raises(NotSignedIn):
        check.verify(_unknown_kid_token("made-up-3"))
    assert len(keys.calls) == 3


def test_T3_failing_key_endpoint_is_retried_no_sooner_than_30_seconds() -> None:
    """Review M1: while cached keys still serve and the endpoint fails, it is
    asked again only after 30 s, however many requests arrive."""
    keys, clock = Keys(), Clock()
    check = verifier(keys, clock)
    check.verify(token())
    keys.down = True
    clock.advance(601)
    assert check.verify(token()).subject
    assert len(keys.calls) == 2
    for _ in range(3):
        clock.advance(9)
        assert check.verify(token()).subject
    assert len(keys.calls) == 2, "the failing endpoint was retried inside 30 s"
    clock.advance(3)
    assert check.verify(token()).subject
    assert len(keys.calls) == 3


def _private_jwk() -> dict[str, Any]:
    import base64

    value = signin.private_key().private_numbers().private_value
    d = base64.urlsafe_b64encode(value.to_bytes(32, "big")).rstrip(b"=").decode("ascii")
    return {**signin.public_jwk(), "d": d}


@pytest.mark.parametrize(
    "jwk",
    [
        pytest.param(_private_jwk(), id="private-key-entry"),
        pytest.param({**signin.public_jwk(), "use": "enc"}, id="encryption-key"),
        pytest.param({**signin.public_jwk(), "alg": "ES384"}, id="other-algorithm"),
        pytest.param({**signin.public_jwk(), "crv": "P-384"}, id="other-curve"),
    ],
)
def test_T3_key_set_entries_that_are_not_public_signing_keys_are_ignored(
    jwk: dict[str, Any],
) -> None:
    """Review m3: only public EC P-256 signing keys count. A key set holding
    nothing else has no usable key, so the token cannot be checked."""
    from app.auth import SignInUnavailable

    with pytest.raises(SignInUnavailable):
        verifier(Keys(signin.key_set(jwk))).verify(token())


class _PlainKeyServer:
    """A loopback HTTP server: `/keys` answers the test key set, `/moved`
    redirects to it."""

    def __init__(self) -> None:
        import http.server

        document = json.dumps(signin.key_set()).encode("utf-8")

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path == "/moved":
                    self.send_response(302)
                    self.send_header("Location", "/keys")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(document)

            def log_message(self, format: str, *args: Any) -> None:
                return None

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def plain_server() -> Any:
    server = _PlainKeyServer()
    yield server
    server.close()


def test_T3_key_fetch_refuses_a_redirect(plain_server: Any) -> None:
    """Review m3: the key set comes from the configured address or not at all."""
    from app.auth import fetch_json

    assert fetch_json(plain_server.url + "/keys")["keys"]
    with pytest.raises(Exception):  # noqa: B017 - any failure; never the redirected keys
        fetch_json(plain_server.url + "/moved")


def test_T3_key_fetch_ignores_proxy_settings_in_the_environment(
    plain_server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review m3: a proxy named in the environment is never used for the keys."""
    from app.auth import fetch_json

    dead = f"http://127.0.0.1:{free_port()}"
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "all_proxy"):
        monkeypatch.setenv(name, dead)
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    assert fetch_json(plain_server.url + "/keys")["keys"]


class _SlowFailingKeys(Keys):
    """A key endpoint that hangs until released, then fails."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def fetch(self, url: str) -> Any:
        self.calls.append(url)
        self.entered.set()
        self.release.wait(10)
        raise ConnectionError("synthetic: the key endpoint timed out")


def test_T3_requests_waiting_during_an_outage_share_one_key_fetch() -> None:
    """Review m1: with no cached keys and a slow, failing endpoint, requests
    that arrive during one fetch wait for its result instead of each queueing
    a fetch of their own. All are 503-unavailable, never 401."""
    from app.auth import SignInUnavailable

    keys = _SlowFailingKeys()
    check = verifier(keys)
    outcomes: list[str] = []

    def one() -> None:
        try:
            check.verify(token())
            outcomes.append("accepted")
        except SignInUnavailable:
            outcomes.append("unavailable")
        except Exception as error:  # noqa: BLE001 - recorded for the assertion
            outcomes.append(type(error).__name__)

    first = threading.Thread(target=one)
    first.start()
    assert keys.entered.wait(5)
    others = [threading.Thread(target=one) for _ in range(7)]
    for thread in others:
        thread.start()
    time.sleep(0.5)  # let the seven reach the wait for the running fetch
    keys.release.set()
    for thread in [first, *others]:
        thread.join(15)
    assert outcomes == ["unavailable"] * 8, outcomes
    assert len(keys.calls) == 1, f"{len(keys.calls)} fetches for one outage"


def test_T3_wait_for_a_running_key_fetch_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review m1: a request never waits without limit behind another's fetch;
    past the bound it is 503-unavailable while that fetch still runs."""
    import app.auth
    from app.auth import SignInUnavailable

    monkeypatch.setattr(app.auth, "KEY_WAIT_S", 0.3)
    keys = _SlowFailingKeys()
    check = verifier(keys)

    def hold() -> None:
        with pytest.raises(SignInUnavailable):
            check.verify(token())

    first = threading.Thread(target=hold)
    first.start()
    try:
        assert keys.entered.wait(5)
        started = time.monotonic()
        with pytest.raises(SignInUnavailable):
            check.verify(token())
        assert time.monotonic() - started < 3
        assert not keys.release.is_set() and len(keys.calls) == 1
    finally:
        keys.release.set()
        first.join(15)


# --- 4. HTTP answers (no database) -------------------------------------------


@pytest.mark.parametrize("method, path, body", ENDPOINTS, ids=[p for _, p, _ in ENDPOINTS])
@pytest.mark.parametrize(
    "header",
    [None, "Basic dXNlcjpwYXNz", "Bearer", "Bearer ", "bearer not-a-token", "Token x"],
    ids=["none", "basic", "bearer-alone", "bearer-empty", "garbage", "other-scheme"],
)
def test_T3_no_usable_token_is_401_before_any_database_work(
    method: str, path: str, body: Any, header: str | None
) -> None:
    db = Untouchable()
    api = client(database=db)
    headers = {"Authorization": header} if header is not None else {}
    assert_error(call(api, method, path, body, headers=headers), 401, "not_signed_in")
    assert not db.touched


REASONS: list[tuple[str, Any, str]] = [
    ("expired", lambda: token(exp=NOW - 60), "session_expired"),
    ("wrong-audience", lambda: token(aud="anon"), "session_expired"),
    ("password", lambda: amr_token([entry("password")]), "sign_in_method_not_allowed"),
    ("no-amr", lambda: amr_token(...), "sign_in_method_not_allowed"),
    ("google-not-gmail", lambda: amr_token([entry("oauth")], OTHER, "google"), "use_email_code"),
]


@pytest.mark.parametrize("method, path, body", ENDPOINTS, ids=[p for _, p, _ in ENDPOINTS])
@pytest.mark.parametrize(
    "make, reason", [(m, r) for _, m, r in REASONS], ids=[n for n, _, _ in REASONS]
)
def test_T3_refused_token_is_401_with_its_reason(
    method: str, path: str, body: Any, make: Any, reason: str
) -> None:
    db = Untouchable()
    api = client(database=db)
    assert_error(
        call(api, method, path, body, headers=bearer(make())), 401, "not_signed_in", reason
    )
    assert not db.touched


@pytest.mark.parametrize("method, path, body", ENDPOINTS, ids=[p for _, p, _ in ENDPOINTS])
def test_T3_keys_unavailable_is_503_sign_in_unavailable(method: str, path: str, body: Any) -> None:
    keys, db = Keys(), Untouchable()
    keys.down = True
    api = client(keys=keys, database=db)
    assert_error(call(api, method, path, body, headers=bearer(token())), 503, "sign_in_unavailable")
    assert not db.touched


@pytest.mark.parametrize("method, path, body", ENDPOINTS, ids=[p for _, p, _ in ENDPOINTS])
def test_T3_database_down_is_503_storage_unavailable(method: str, path: str, body: Any) -> None:
    api = client(database=unreachable())
    assert_error(call(api, method, path, body, headers=bearer(token())), 503, "storage_unavailable")


@pytest.mark.parametrize("method, path, body", ENDPOINTS, ids=[p for _, p, _ in ENDPOINTS])
def test_T3_invalid_token_with_database_down_is_still_401(
    method: str, path: str, body: Any
) -> None:
    """401 and 503 kept apart: the token is judged before storage."""
    api = client(database=unreachable())
    assert_error(
        call(api, method, path, body, headers=bearer(token(exp=NOW - 60))),
        401,
        "not_signed_in",
        "session_expired",
    )


@pytest.mark.parametrize(
    "path, body",
    [
        ("/api/account", {}),
        ("/api/account", {"time_zone": 5}),
        ("/api/account", {"time_zone": ""}),
        ("/api/account", {"time_zone": "Asia/Karachi", "subject": str(uuid4())}),
        ("/api/consent/items", {"items": []}),
        ("/api/consent/items", {"items": [{"key": "not_an_item", "text_version": "0" * 64}]}),
        ("/api/consent/items", {"items": [{"key": "adult_caregiver", "text_version": "XYZ"}]}),
        ("/api/consent/storage", {"storage_on": True, "text_version": "0" * 64}),
        ("/api/consent/storage", {"storage_on": "yes", "text_version": "0" * 64, "version": None}),
        ("/api/consent/storage", {"storage_on": True, "text_version": "0" * 64, "version": 0}),
    ],
)
def test_T3_invalid_body_is_400_invalid_input_before_any_database_work(
    path: str, body: Any
) -> None:
    db = Untouchable()
    api = client(database=db)
    method = "PUT" if path.endswith("storage") else "POST"
    assert_error(call(api, method, path, body, headers=bearer(token())), 400, "invalid_input")
    assert not db.touched


def test_T3_invalid_body_without_token_is_401_not_400() -> None:
    api = client()
    response = call(api, "POST", "/api/account", {"no": "time zone"})
    assert_error(response, 401, "not_signed_in")


def test_T3_body_over_16_kib_is_400_before_any_database_work() -> None:
    """Review m3: a valid body padded past 16 KiB is refused unread; one just
    under the cap is read as usual."""
    padded = b'{"time_zone": "Asia/Karachi"' + b" " * 16_384 + b"}"
    db = Untouchable()
    api = client(database=db)
    headers = {**bearer(token()), "Content-Type": "application/json"}
    response = api.post("/api/account", content=padded, headers=headers)
    assert_error(response, 400, "invalid_input")
    assert not db.touched
    under = b'{"time_zone": 5' + b" " * 16_000 + b"}"  # read, then refused on its field
    response = api.post("/api/account", content=under, headers=headers)
    body = assert_error(response, 400, "invalid_input")
    assert [f["field"] for f in body.get("fields", [])] == ["time_zone"], body


def test_T3_health_check_never_waits_for_the_worker_threads() -> None:
    """Review m1: the protected routes run in the worker thread pool, where
    requests can wait on Supabase's keys. The host's health check must still
    answer, so its handler runs on the event loop, not in that pool."""
    import inspect

    from app.api import create_app

    app = create_app(None)
    handlers = [
        route.endpoint  # type: ignore[attr-defined]
        for route in app.routes
        if getattr(route, "path", None) == "/api/health"
    ]
    assert len(handlers) == 1
    assert inspect.iscoroutinefunction(handlers[0])


def test_T3_error_messages_never_repeat_submitted_values() -> None:
    api = client()
    response = call(
        api,
        "POST",
        "/api/account",
        {"time_zone": 5, "extra": CANARY},
        headers=bearer(token(email=CANARY_EMAIL)),
    )
    assert_error(response, 400, "invalid_input")
    assert CANARY not in response.text


# --- 5. FamilyScope and the lookup -------------------------------------------

APP_DIR = BACKEND / "app"
SCOPE_HOMES = ("app/auth/", "app/records/")


def scope_constructions(source: str) -> list[str]:
    """Ways this module could build a FamilyScope (T2 note n2). Allowed: an
    unaliased import of the name, its use in annotations and as the type in
    isinstance. Anything else that names it, an aliased import, the name in a
    string, or dataclasses.replace (which copies a scope with a new family)
    counts."""
    tree = ast.parse(source)
    allowed: set[int] = set()
    for node in ast.walk(tree):
        annotations: list[ast.expr | None] = []
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            args = node.args
            annotations += [a.annotation for a in args.args + args.kwonlyargs + args.posonlyargs]
            annotations += [
                args.vararg and args.vararg.annotation,
                args.kwarg and args.kwarg.annotation,
            ]
            annotations.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            annotations.append(node.annotation)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "isinstance"
            and len(node.args) == 2
        ):
            annotations.append(node.args[1])
        for annotation in annotations:
            if annotation is not None:
                allowed.update(id(n) for n in ast.walk(annotation))
    found: list[str] = []
    for node in ast.walk(tree):
        if id(node) in allowed:
            continue
        if isinstance(node, ast.Name) and node.id == "FamilyScope":
            found.append("uses FamilyScope as a value")
        elif isinstance(node, ast.Attribute) and node.attr == "FamilyScope":
            found.append("uses records.FamilyScope as a value")
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "FamilyScope" and alias.asname not in (None, "FamilyScope"):
                    found.append("imports FamilyScope under another name")
                if alias.name == "replace" and node.module == "dataclasses":
                    found.append("imports dataclasses.replace")
        elif (
            isinstance(node, ast.Attribute)
            and node.attr == "replace"
            and (isinstance(node.value, ast.Name) and node.value.id == "dataclasses")
        ):
            found.append("uses dataclasses.replace")
        elif isinstance(node, ast.Constant) and node.value == "FamilyScope":
            found.append("names FamilyScope in a string")
    return found


@pytest.mark.parametrize(
    "source",
    [
        "from app.records import FamilyScope\nFamilyScope(x)\n",
        "from app import records\nrecords.FamilyScope(x)\n",
        "from app.records import FamilyScope as S\nS(x)\n",
        "from app.records import FamilyScope\nmake = FamilyScope\n",
        "import dataclasses\ndataclasses.replace(scope, family_id=x)\n",
        "from dataclasses import replace\nreplace(scope, family_id=x)\n",
        "from app import records\ngetattr(records, 'FamilyScope')(x)\n",
        "from app.records import FamilyScope\nobject.__new__(FamilyScope)\n",
    ],
    ids=["call", "attribute", "alias", "reference", "replace", "replace-import", "getattr", "new"],
)
def test_T3_scope_guard_catches_every_construction(source: str) -> None:
    assert scope_constructions(source)


def test_T3_scope_guard_allows_imports_annotations_and_isinstance() -> None:
    source = (
        "from app.records import FamilyScope, family_transaction\n"
        "def f(scope: FamilyScope) -> FamilyScope | None:\n"
        "    held: FamilyScope = scope\n"
        "    assert isinstance(held, FamilyScope)\n"
        "    return held\n"
    )
    assert scope_constructions(source) == []


def test_T3_only_the_auth_module_builds_a_family_scope() -> None:
    builders: dict[str, list[str]] = {}
    for path in sorted(APP_DIR.rglob("*.py")):
        relative = path.relative_to(BACKEND).as_posix()
        found = scope_constructions(path.read_text(encoding="utf-8"))
        if found:
            builders[relative] = found
    outside = {p: f for p, f in builders.items() if not p.startswith(SCOPE_HOMES)}
    assert outside == {}
    # And the auth module is where scopes come from.
    assert any(p.startswith("app/auth/") for p in builders), builders


def test_T3_family_lookup_receives_the_verified_subject_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.auth.family

    calls: list[tuple[Any, Any]] = []

    def spy(connection: Any, subject: Any) -> None:
        calls.append((connection, subject))
        return None

    monkeypatch.setattr(app.auth.family, "signed_in_family", spy)
    db = Sentinel()
    api = client(database=db)
    subject, other = uuid4(), uuid4()
    response = api.get(
        "/api/session",
        params={"sub": str(other), "subject": str(other), "family_id": str(uuid4())},
        headers={
            **bearer(token(sub=str(subject))),
            "X-Subject": str(other),
            "X-User-Id": str(other),
            "X-Family-Id": str(uuid4()),
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["account"] is False
    assert calls == [(db.connection, subject)]
    assert type(calls[0][1]) is UUID


# --- 6. The shared fake sign-in ----------------------------------------------


@pytest.mark.parametrize("method", ["email_code", "google"])
def test_T3_test_token_maker_signs_tokens_the_test_build_accepts(method: str) -> None:
    made = signin.make_token(supabase_url=SUPABASE_URL, user="parent-a", method=method)  # type: ignore[arg-type]
    identity = accepted(made)
    assert identity.subject == signin.subject_for("parent-a")


def test_T3_test_key_is_not_trusted_without_the_test_key_set() -> None:
    """A verifier given another key set (as a real project's) refuses the
    test key's tokens: nothing in the app trusts the test key by itself."""
    other = Keys(signin.key_set(signin.public_jwk(signin.private_key("project"), "project-key")))
    assert refused(signin.make_token(supabase_url=SUPABASE_URL, user="parent-a"), other) == (
        "session_expired"
    )


def _run_signin(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "testhooks.signin", *args],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )


class KeyServer:
    """`python -m testhooks.signin serve` on a free loopback port."""

    def __init__(self) -> None:
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "testhooks.signin", "serve", "--port", str(self.port)],
            cwd=BACKEND,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        wait_until(lambda: port_open(self.port))

    def stop(self) -> None:
        self.proc.terminate()
        self.proc.wait(10)


@pytest.fixture
def key_server() -> Any:
    server = KeyServer()
    try:
        yield server
    finally:
        server.stop()


@pytest.mark.parametrize("method", ["email_code", "google"])
def test_T3_token_command_prints_a_token_the_test_build_accepts(
    key_server: KeyServer, method: str
) -> None:
    """The frontend's browser run: the key server and the token command,
    checked through the production key fetch over real loopback HTTP."""
    from app.auth import TokenVerifier
    from app.services import Services

    result = _run_signin(
        "token", "--supabase-url", key_server.url, "--user", "parent-b", "--method", method
    )
    assert result.returncode == 0, result.stderr
    printed = result.stdout.strip()
    assert printed.count(".") == 2 and "\n" not in printed
    # The production fetch (no fetch_keys override), pointed at the key server.
    services = Services.from_settings(t3_settings(SUPABASE_URL=key_server.url))
    assert isinstance(services.verifier, TokenVerifier)
    assert services.verifier.verify(printed).subject == signin.subject_for("parent-b")


def test_T3_token_command_gives_the_same_subject_and_a_new_session() -> None:
    first = _run_signin("token", "--supabase-url", SUPABASE_URL, "--user", "parent-c")
    second = _run_signin("token", "--supabase-url", SUPABASE_URL, "--user", "parent-c")
    claims = [json.loads(_payload(r.stdout.strip())) for r in (first, second)]
    assert claims[0]["sub"] == claims[1]["sub"] == str(signin.subject_for("parent-c"))
    assert claims[0]["session_id"] != claims[1]["session_id"]
    assert claims[0]["amr"][0]["method"] == "otp"


def _payload(text: str) -> str:
    import base64

    part = text.split(".")[1]
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)).decode()


def test_T3_key_server_refuses_non_loopback_addresses() -> None:
    result = _run_signin("serve", "--host", "0.0.0.0", "--port", str(free_port()))  # noqa: S104
    assert result.returncode != 0


# --- 7. Accounts (database) --------------------------------------------------


@pytest.fixture(scope="module")
def login() -> Any:
    with service_login() as conninfo:
        yield conninfo


@pytest.fixture
def api(login: str) -> Any:
    return client(database=database(login))


@pytest.mark.database
def test_T3_session_before_and_after_the_account(api: Any) -> None:
    parent = Parent(api)
    before = parent.session()
    assert before["account"] is False
    assert before["next_step"] == "account"
    assert before["storage_on"] is None
    assert before["family_safety_mark"] is None
    assert "account_ref" not in before
    assert before["limits"]["alias_max_chars"] == 40
    assert before["limits"]["birth_year_min"] < before["limits"]["birth_year_max"]

    created = parent.create("Asia/Karachi")
    assert created.status_code == 201, created.text
    body = created.json()
    assert_schema(body, "Session")
    assert body["account"] is True and body["next_step"] == "consent"
    assert body["storage_on"] is None and body["family_safety_mark"] is None
    UUID(body["account_ref"])

    after = parent.session()
    assert after == body
    family = family_of(parent.subject)
    assert family is not None
    assert admin_rows("SELECT time_zone FROM family.family WHERE family_id = %s", (family,)) == [
        ("Asia/Karachi",)
    ]


@pytest.mark.database
def test_T3_account_creates_family_account_caregiver_and_settings_together(api: Any) -> None:
    parent = Parent(api)
    assert parent.create().status_code == 201
    family = family_of(parent.subject)
    for table in ("family", "account", "caregiver", "settings"):
        rows = admin_rows(f"SELECT count(*) FROM family.{table} WHERE family_id = %s", (family,))  # noqa: S608
        assert rows == [(1,)], table
    assert admin_rows(
        """SELECT country, checkins_on, prompt_start::text, prompt_end::text, version
           FROM family.settings WHERE family_id = %s""",
        (family,),
    ) == [(None, True, "09:00:00", "20:00:00", 1)]


@pytest.mark.database
def test_T3_second_account_call_is_200_and_changes_nothing(api: Any) -> None:
    parent = Parent(api)
    first = parent.create("Asia/Karachi")
    assert first.status_code == 201
    parent.sign_in_again()
    second = parent.create("Europe/London")
    assert second.status_code == 200, second.text
    assert_schema(second.json(), "Session")
    assert second.json()["account_ref"] == first.json()["account_ref"]
    family = family_of(parent.subject)
    assert admin_rows("SELECT time_zone FROM family.family WHERE family_id = %s", (family,)) == [
        ("Asia/Karachi",)
    ]
    assert admin_rows(
        "SELECT count(*) FROM family.account WHERE subject = %s", (parent.subject,)
    ) == [(1,)]


@pytest.mark.database
@pytest.mark.parametrize("zone", ["Asia/Calcutta", "UTC", "America/Argentina/Buenos_Aires"])
def test_T3_every_server_time_zone_name_is_accepted(api: Any, zone: str) -> None:
    parent = Parent(api)
    assert parent.create(zone).status_code == 201
    family = family_of(parent.subject)
    assert admin_rows("SELECT time_zone FROM family.family WHERE family_id = %s", (family,)) == [
        (zone,)
    ]


@pytest.mark.database
@pytest.mark.parametrize("zone", ["Mars/Olympus_Mons", "Asia/karachi ", "+05:00"])
def test_T3_unknown_time_zone_is_400_and_nothing_is_created(api: Any, zone: str) -> None:
    parent = Parent(api)
    response = parent.create(zone)
    assert_error(response, 400, "invalid_input", "time_zone_unknown")
    assert family_of(parent.subject) is None
    assert parent.session()["account"] is False


@pytest.mark.database
@pytest.mark.parametrize("method, path, body", ENDPOINTS[2:], ids=[p for _, p, _ in ENDPOINTS[2:]])
def test_T3_family_operations_need_an_account(api: Any, method: str, path: str, body: Any) -> None:
    parent = Parent(api)
    assert_error(parent.call(method, path, body), 403, "not_allowed", "account_required")
    assert family_of(parent.subject) is None


@pytest.mark.database
def test_T3_two_concurrent_first_requests_create_one_family(api: Any) -> None:
    """Deterministic race: a held transaction owns the subject's unique
    index entry while both requests reach their insert and wait on it; then
    it rolls back, one request commits the family (201) and the other,
    refused on the unique subject, looks up again and returns it (200)."""
    import psycopg

    from tests.t2_support import APP, NOW, connect, transaction

    parent = Parent(api)
    blocker_family = uuid4()
    results: list[Any] = []

    def first_request() -> None:
        results.append(Parent(api, subject=parent.subject).create())

    threads = [threading.Thread(target=first_request) for _ in range(2)]
    baseline = lock_waiters()
    with connect() as db, transaction(db, APP, blocker_family):
        db.execute(
            "INSERT INTO family.family (family_id, created_at, time_zone) VALUES (%s, %s, 'UTC')",
            (blocker_family, NOW),
        )
        db.execute(
            """INSERT INTO family.account (family_id, id, subject, created_at)
               VALUES (%s, %s, %s, %s)""",
            (blocker_family, uuid4(), parent.subject, NOW),
        )
        for thread in threads:
            thread.start()
        # Both requests are waiting on the held subject.
        wait_until(lambda: lock_waiters() >= baseline + 2)
        raise psycopg.Rollback()
    for thread in threads:
        thread.join(30)
    assert sorted(r.status_code for r in results) == [200, 201], [r.text for r in results]
    assert results[0].json()["account_ref"] == results[1].json()["account_ref"]
    assert admin_rows(
        "SELECT count(*) FROM family.account WHERE subject = %s", (parent.subject,)
    ) == [(1,)]
    family = family_of(parent.subject)
    assert admin_rows("SELECT count(*) FROM family.family WHERE family_id = %s", (family,)) == [
        (1,)
    ]


@pytest.mark.database
def test_T3_two_concurrent_first_requests_without_a_blocker(api: Any) -> None:
    """The same race, released together: one family whichever wins."""
    parent = Parent(api)
    barrier = threading.Barrier(4)
    results: list[Any] = []

    def first_request() -> None:
        barrier.wait(10)
        results.append(Parent(api, subject=parent.subject).create())

    threads = [threading.Thread(target=first_request) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(r.status_code for r in results) == [200, 200, 200, 201]
    assert len({r.json()["account_ref"] for r in results}) == 1
    assert admin_rows(
        "SELECT count(*) FROM family.account WHERE subject = %s", (parent.subject,)
    ) == [(1,)]


@pytest.mark.database
def test_T3_email_code_and_google_for_one_gmail_address_reach_one_family(api: Any) -> None:
    """Supabase joins the two sign-ins to one user, so both tokens carry the
    same subject (SUPABASE.md step 12 confirms this on a hosted project)."""
    subject = uuid4()
    by_code = Parent(api, subject=subject, method="email_code", email=CANARY_GMAIL)
    by_google = Parent(api, subject=subject, method="google", email=CANARY_GMAIL.upper())
    created = by_code.create()
    assert created.status_code == 201
    session = by_google.session()
    assert session["account"] is True
    assert session["account_ref"] == created.json()["account_ref"]
    assert by_google.create().status_code == 200
    assert admin_rows("SELECT count(*) FROM family.account WHERE subject = %s", (subject,)) == [
        (1,)
    ]


@pytest.mark.database
def test_T3_request_data_never_chooses_the_family(api: Any) -> None:
    """Falsification: another parent's subject or account in the request
    changes nothing; each token reaches only its own family."""
    a, b = Parent(api), Parent(api)
    ref_a = a.create().json()["account_ref"]
    ref_b = b.create().json()["account_ref"]
    assert ref_a != ref_b
    response = api.get(
        "/api/session",
        params={"sub": str(b.subject), "account_ref": ref_b},
        headers={**bearer(a.token()), "X-Subject": str(b.subject)},
    )
    assert response.status_code == 200
    assert response.json()["account_ref"] == ref_a


@pytest.mark.database
@pytest.mark.linux_only
def test_T3_started_api_accepts_the_token_command_end_to_end(
    login: str, key_server: KeyServer, tmp_path: Path
) -> None:
    """The frontend's browser run, server side: `python -m app` with the test
    configuration, the key server, and a token from the command."""
    queue = tmp_path / "queue"
    queue.mkdir(mode=0o700)
    env = base_env(queue)
    env.update(SUPABASE_URL=key_server.url, APP_DATABASE_URL=login)
    import urllib.request

    made = _run_signin("token", "--supabase-url", key_server.url, "--user", f"e2e-{uuid4()}")
    assert made.returncode == 0, made.stderr
    printed = made.stdout.strip()
    proc = AppProcess(env, tmp_path / "api.log", args=["--accept-queue-volume-reset"]).start()
    try:
        assert proc.wait_healthy_or_exit(), proc.codes()
        request = urllib.request.Request(
            f"http://127.0.0.1:{proc.port}/api/session", headers=bearer(printed)
        )
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
            assert response.status == 200
            body = json.loads(response.read())
        assert body["account"] is False and body["next_step"] == "account"
    finally:
        proc.terminate()
    log = (tmp_path / "api.log").read_text(encoding="utf-8")
    assert printed.split(".")[2] not in log


# --- 8. Logs (SR-21) ---------------------------------------------------------


def _all_output(capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture) -> str:
    captured = capsys.readouterr()
    return captured.out + captured.err + caplog.text


def test_T3_no_email_token_or_submitted_value_in_logs_without_database(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    tokens = [
        token(email=CANARY_EMAIL),
        amr_token([entry("oauth")], CANARY_EMAIL, "google"),
        amr_token([entry("password")], CANARY_EMAIL),
        token(email=CANARY_EMAIL, exp=NOW - 60),
    ]
    api = client(database=unreachable())
    for made in tokens:
        api.get("/api/session", headers=bearer(made))
        api.post("/api/account", json={"time_zone": CANARY}, headers=bearer(made))
        api.post("/api/account", json={"time_zone": 7, "x": CANARY}, headers=bearer(made))
    keys = Keys()
    keys.down = True
    client(keys=keys).get("/api/session", headers=bearer(tokens[0]))
    out = _all_output(capsys, caplog)
    assert CANARY not in out
    for made in tokens:
        assert made not in out
        assert made.split(".")[2] not in out


class _FailingDatabase:
    """A database whose first statement fails with an error carrying data,
    as Postgres puts row values and names into its messages."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    @contextmanager
    def connect(self) -> Iterator[Any]:
        error = self.error

        class Connection:
            def execute(self, *args: Any, **kwargs: Any) -> Any:
                raise error

            def cursor(self, *args: Any, **kwargs: Any) -> Any:
                raise error

            def transaction(self, *args: Any, **kwargs: Any) -> Any:
                raise error

        yield Connection()


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(
            lambda: psycopg.errors.ForeignKeyViolation(
                f'Key (subject)=({CANARY}) is not present in table "account"'
            ),
            id="foreign-key",
        ),
        pytest.param(
            lambda: psycopg.errors.InternalError_(f"synthetic failure near {CANARY}"),
            id="internal",
        ),
        pytest.param(
            lambda: psycopg.OperationalError(f'connection to "{CANARY}" failed'),
            id="operational",
        ),
    ],
)
def test_T3_database_error_detail_never_reaches_the_logs(
    error: Any, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """Review M1 (SR-21): a database failure is 503 and is logged only as its
    error type and SQLSTATE, never its message or detail."""
    caplog.set_level("DEBUG")
    raised = error()
    api = client(database=_FailingDatabase(raised))
    capsys.readouterr()
    response = api.get("/api/session", headers=bearer(token()))
    assert_error(response, 503, "storage_unavailable")
    out = _all_output(capsys, caplog)
    assert CANARY not in out
    assert CANARY not in response.text
    records = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    failed = [r for r in records if r.get("code") == "storage_failed"]
    assert len(failed) == 1, records
    assert failed[0]["exception"] == type(raised).__name__
    assert failed[0]["sqlstate"] == (raised.sqlstate or "none")


@pytest.mark.database
def test_T3_no_email_or_token_in_logs_through_an_account_flow(
    api: Any, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    parent = Parent(api, method="google", email=CANARY_GMAIL)
    issued = [parent.token()]
    parent.session()
    parent.create()
    parent.create()
    parent.consent()
    parent.accept()
    parent.choose(True)
    parent.call("POST", "/api/account", {"time_zone": f"Mars/{CANARY}"})
    issued.append(parent.token())
    out = _all_output(capsys, caplog)
    assert CANARY not in out
    for made in issued:
        assert made.split(".")[2] not in out
