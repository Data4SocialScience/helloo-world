import { useState, lazy, Suspense } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { noteFault, silenceRawFaults } from "../app/faults";
import { createSignIn } from "../sign-in/sign-in";
import { Button, TextField, Notice } from "../ui/controls";
import logo from "../features/sign-in/google-logo/google-g.png";
import "../ui/base.css";
import { clearDrafts, clearUnsent, verified, hasDrafts } from "./unsent";
window.addEventListener("beforeunload", (event) => {
  if (hasDrafts()) {
    event.preventDefault();
  }
});
import type { Staff } from "./policy";
import { staffApi } from "./api";

silenceRawFaults();
const code = new URLSearchParams(location.search).get("code");
const cancelled = location.search.includes("error=") || location.hash.includes("error=");
history.replaceState(null, "", "/staff/");
const expired =
  "Sign in again with your email code to recover unsent text on this tab. If a decision was pending, use may continue. Check history before deciding again.";
const auth = createSignIn(
  { address: import.meta.env.VITE_SIGN_IN_ADDRESS, key: import.meta.env.VITE_SIGN_IN_KEY },
  "staff",
);
const node = document.getElementById("root");
if (!node) throw Error("Missing root");
const root = createRoot(node, {
  onCaughtError: noteFault,
  onUncaughtError: noteFault,
  onRecoverableError: noteFault,
});
const Workspace = lazy(() => import("./workspace"));
let lifetime = new AbortController();
let active = "";
let unconfirmed: (() => boolean) | undefined;
// The tab channel and the sign-in client may both report the same departure.
let pendingWarning = false;
const warning = "A decision wasn’t confirmed. Use may continue. Tell another clinician.";
let refresh: (() => void) | undefined;
function reset() {
  pendingWarning = unconfirmed?.() ?? pendingWarning;
  unconfirmed = undefined;
  refresh = undefined;
  lifetime.abort();
  if (node) node.hidden = false;
  lifetime = new AbortController();
  active = "";
}
function leave(status = 0) {
  if (status !== 401) clearUnsent();
  reset();
  root.render(
    <Login
      pending={pendingWarning}
      key={crypto.randomUUID()}
      notice={status === 403 ? "Access unavailable." : status === 401 ? expired : ""}
    />,
  );
  void auth.signOutHere(status !== 401);
}
function Login({ notice = "", pending }: { notice?: string; pending?: boolean }) {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [value, setValue] = useState("");
  const [message, setMessage] = useState(notice);
  const [busy, setBusy] = useState(false);
  async function submit(google = false) {
    if (busy) return;
    setBusy(true);
    setMessage("");
    try {
      if (google) {
        const url = await auth.googleAddress();
        if (url) {
          location.assign(url);
          return;
        }
      } else if (!sent) {
        const result = await auth.sendCode(email.trim());
        if (result === "sent") {
          setSent(true);
          return;
        }
      } else if ((await auth.checkCode(email.trim(), value.trim())) === "signed_in") return;
      setMessage("Sign-in failed. Check your details and try again.");
    } catch {
      setMessage("Sign-in unavailable. Try again.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <main>
      <p className="wordmark">Parvarish · Staff</p>
      <h1>Staff sign-in</h1>
      <p>Use your separate staff account.</p>
      {pending && <Notice kind="problem">{warning}</Notice>}
      {message && <Notice kind="problem">{message}</Notice>}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        {sent ? (
          <TextField
            label="Email code"
            inputMode="numeric"
            autoComplete="one-time-code"
            required
            value={value}
            onChange={(e) => {
              setValue(e.target.value);
            }}
          />
        ) : (
          <TextField
            label="Email address"
            type="email"
            required
            value={email}
            onChange={(e) => {
              setEmail(e.target.value);
            }}
          />
        )}
        <Button type="submit" busy={busy && "Checking…"}>
          {sent ? "Sign in" : "Send code"}
        </Button>
        {sent && (
          <Button
            kind="quiet"
            onClick={() => {
              auth.giveUpCode();
              setSent(false);
              setValue("");
            }}
          >
            Different email
          </Button>
        )}
      </form>
      {!sent && (
        <>
          <p className="or">or</p>
          <button className="button google" disabled={busy} onClick={() => void submit(true)}>
            <img src={logo} alt="" width="40" height="40" />
            Continue with Google
          </button>
        </>
      )}
    </main>
  );
}
async function check() {
  reset();
  const { signal } = lifetime;
  root.render(<main role="status">Checking access…</main>);
  try {
    const who = await auth.current();
    signal.throwIfAborted();
    if (who === "unavailable") throw Error();
    if (typeof who === "string") {
      root.render(<Login />);
      return;
    }
    pendingWarning = false;
    active = who.id;
    let permitted: Staff | undefined;
    const api = staffApi(auth, who.id, signal, leave, () => permitted);
    unconfirmed = api.unconfirmed;
    let staff = await api.session();
    signal.throwIfAborted();
    if (
      !staff.staff_id ||
      !staff.roles.some((r) =>
        ["author", "clinical_reviewer", "reviewer", "publisher", "product_owner"].includes(r),
      )
    ) {
      leave(403);
      return;
    }
    if (!staff.roles.includes("author")) clearDrafts();
    verified(who.id, staff.staff_id);
    permitted = staff;
    let place: { top: number; focus: Element | null } | undefined;
    // A temporary access failure must never dispose of an outstanding decision.
    let sequence = 0;
    let away = false;
    function render(state: "checking" | "failed" | "ready" = "ready") {
      root.render(
        <>
          {state === "checking" && <main role="status">Checking access…</main>}
          {state === "failed" && (
            <main>
              <h1>Access could not be checked</h1>
              <p>Any pending decision is unconfirmed. Use may continue.</p>
              <Button onClick={() => void resume()}>Retry</Button>{" "}
              <Button
                kind="quiet"
                onClick={() => {
                  leave();
                }}
              >
                Sign out
              </Button>
            </main>
          )}
          <div hidden={state !== "ready"}>
            <Suspense fallback={<main>Opening library…</main>}>
              <Workspace
                staff={staff}
                api={api}
                signOut={() => {
                  leave();
                }}
              />
            </Suspense>
          </div>
        </>,
      );
    }
    async function resume() {
      if (!node || signal.aborted) return;
      const turn = ++sequence;
      const obsolete = () => signal.aborted || turn !== sequence;
      place ??= { top: window.scrollY, focus: document.activeElement };
      permitted = undefined;
      node.hidden = true;
      if (away || document.hidden) return;
      flushSync(() => {
        render("checking");
      });
      node.hidden = false;
      try {
        const current = await api.session();
        if (obsolete()) return;
        if (!current.staff_id || !Array.isArray(current.roles) || !Array.isArray(current.review_classes))
          throw Error();
        if (
          current.staff_id !== staff.staff_id ||
          !current.roles.some((r) =>
            ["author", "clinical_reviewer", "reviewer", "publisher", "product_owner"].includes(r),
          )
        ) {
          leave(403);
          return;
        }
        if (
          JSON.stringify(current.roles) !== JSON.stringify(staff.roles) ||
          JSON.stringify(current.review_classes) !== JSON.stringify(staff.review_classes)
        ) {
          if (!current.roles.includes("author")) clearDrafts();
          staff = current;
        }
        flushSync(() => {
          render();
        });
        permitted = staff;
      } catch {
        if (obsolete()) return;
        flushSync(() => {
          render("failed");
        });
      }
      if (permitted) {
        window.scrollTo(0, place.top);
        if (place.focus instanceof HTMLElement && place.focus.isConnected)
          place.focus.focus({ preventScroll: true });
        else if (place.focus && place.focus !== document.body)
          document.querySelector<HTMLElement>("#Decision h2")?.focus();
        place = undefined;
      } else {
        node.querySelector<HTMLElement>("main button")?.focus();
      }
    }
    refresh = () => void resume();
    document.addEventListener("visibilitychange", refresh, { signal });
    window.addEventListener(
      "pagehide",
      () => {
        away = true;
        void resume();
      },
      { signal },
    );
    window.addEventListener(
      "pageshow",
      (event) => {
        if (event.persisted) {
          away = false;
          void resume();
        }
      },
      { signal },
    );
    render();
    if (document.hidden) void resume();
  } catch {
    if (!signal.aborted)
      root.render(
        <main>
          <h1>Access could not be checked</h1>
          <Button onClick={() => void check()}>Retry</Button>{" "}
          <Button
            kind="quiet"
            onClick={() => {
              leave();
            }}
          >
            Sign out
          </Button>
        </main>,
      );
  }
}
auth.onChange((change) => {
  if (change.kind === "signed_out") {
    if (change.onPurpose) clearUnsent();
    reset();
    root.render(<Login pending={pendingWarning} notice={change.onPurpose ? "" : expired} />);
  } else if (change.who.id !== active) void check();
  else refresh?.();
});
if (code) {
  void auth
    .finishGoogle({ code, result: "code", returnTo: "/staff/", inWindow: false })
    .then((result) => {
      if (result !== "signed_in") root.render(<Login notice="Sign-in failed." />);
    })
    .catch(() => {
      leave(401);
    });
} else if (cancelled) root.render(<Login notice="Sign-in cancelled." />);
else void check();
