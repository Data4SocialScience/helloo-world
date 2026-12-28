// Late replies. Whatever was asked for an earlier account must never reach the
// next one: each test holds a reply until someone else has signed in.
import { describe, expect, it, vi } from "vitest";
import type { Pass, SignIn, SignInChange, Who } from "../sign-in/sign-in";
import { emailOf, FakeServices, type FamilyName } from "../test/fake";
import { connect } from "../test/open-app";
import { createAccount } from "./account";

function setUp(first: FamilyName) {
  const fake = new FakeServices();
  connect(fake);
  const person = (family: FamilyName) => {
    const { access_token, user } = fake.startSession(fake.addFamily(family));
    return { who: { id: user.id, email: user.email } satisfies Who, token: access_token };
  };
  const a = person(first);
  const b = person("FAM-B");
  let tell: (change: SignInChange) => void = () => undefined;
  const passFor = vi.fn<SignIn["passFor"]>((id) =>
    Promise.resolve({ state: "ready", token: id === a.who.id ? a.token : b.token }),
  );
  const signOutHere = vi.fn<SignIn["signOutHere"]>(() => Promise.resolve());
  const signIn: SignIn = {
    current: () => Promise.resolve(a.who),
    onChange: (listener) => {
      tell = listener;
    },
    passFor,
    signOutHere,
    sendCode: () => Promise.resolve("sent"),
    checkCode: () => Promise.resolve("signed_in"),
    giveUpCode: () => undefined,
    googleAddress: () => Promise.resolve(null),
    finishGoogle: () => Promise.resolve("failed"),
    onGoogleWindow: () => () => undefined,
    signOutEverywhere: () => Promise.resolve("done"),
    close: () => undefined,
  };
  const open = () =>
    createAccount({
      signIn,
      googleReturn: null,
      goTo: () => Promise.resolve(),
      currentPath: () => "/home",
      reload: () => undefined,
    });
  const signedIn = (who: Who) => {
    tell({ kind: "signed_in", who });
  };
  return { fake, a, b, passFor, signOutHere, open, signedIn };
}

type Account = ReturnType<typeof createAccount>;

/** Waits until the page belongs to `who` and nothing is being checked. */
async function belongsTo(account: Account, who: Who) {
  await vi.waitFor(() => {
    expect(account.getState()).toMatchObject({ status: "ready", who });
  });
  const state = account.getState();
  if (state.status !== "ready") {
    throw new Error("not ready");
  }
  return state;
}

/** Long enough for a late reply to have done whatever it does. */
const settle = () => new Promise((resolve) => setTimeout(resolve, 50));

describe("a late reply for the parent before", () => {
  it("their session doesn't open under the next person's sign-in", async () => {
    const { fake, b, open, signedIn } = setUp("FAM-A");
    const answered = fake.hold("GET /api/session");
    const account = open();
    await vi.waitFor(() => {
      expect(fake.operations()).toContain("GET /api/session");
    });
    signedIn(b.who);
    const theirs = await belongsTo(account, b.who);
    answered();
    await settle();
    expect(account.getState()).toBe(theirs);
  });

  it("a failed one doesn't close the next person's page", async () => {
    const { fake, b, open, signedIn } = setUp("FAM-A");
    fake.plan("GET /api/session", "down");
    const answered = fake.hold("GET /api/session");
    const account = open();
    await vi.waitFor(() => {
      expect(fake.operations()).toContain("GET /api/session");
    });
    signedIn(b.who);
    const theirs = await belongsTo(account, b.who);
    answered();
    await settle();
    expect(account.getState()).toBe(theirs);
  });

  it("their coming back doesn't put their session on the next person's page", async () => {
    const { fake, a, b, passFor, open, signedIn } = setUp("FAM-A");
    const account = open();
    const { api } = await belongsTo(account, a.who);
    passFor.mockResolvedValueOnce({ state: "ended" });
    await api.listChildren();
    expect(account.getState()).toMatchObject({ ended: { state: "asking" } });

    const asked = fake.operations().length;
    const answered = fake.hold("GET /api/session");
    signedIn(a.who);
    await vi.waitFor(() => {
      expect(fake.operations().slice(asked)).toContain("GET /api/session");
    });
    signedIn(b.who);
    const theirs = await belongsTo(account, b.who);
    answered();
    await settle();
    expect(account.getState()).toBe(theirs);
  });

  it("their ended sign-in neither covers the next person's page nor signs them out", async () => {
    const { a, b, passFor, signOutHere, open, signedIn } = setUp("FAM-A");
    const account = open();
    const { api } = await belongsTo(account, a.who);
    let ended: ((pass: Pass) => void) | undefined;
    passFor.mockReturnValueOnce(
      new Promise((resolve) => {
        ended = resolve;
      }),
    );
    const asked = api.listChildren();
    signedIn(b.who);
    const theirs = await belongsTo(account, b.who);
    ended?.({ state: "ended" });
    await asked;
    await settle();
    expect(account.getState()).toBe(theirs);
    expect(signOutHere).not.toHaveBeenCalled();
    expect(emailOf("FAM-B")).toBe(b.who.email);
  });
});
