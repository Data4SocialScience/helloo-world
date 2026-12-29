import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createAccount } from "../account/account";
import { FakeServices } from "../test/fake";
import { connect } from "../test/open-app";
import { ATTEMPT_STORAGE_PREFIX, FAKE_SIGN_IN, SIGN_IN_STORAGE_KEY } from "./settings";
import { createSignIn, type SignIn } from "./sign-in";

const opened: SignIn[] = [];
let fake: FakeServices;

beforeEach(() => {
  fake = new FakeServices();
  connect(fake);
});

afterEach(() => {
  for (const client of opened.splice(0)) {
    client.close();
  }
  vi.restoreAllMocks();
  localStorage.clear();
});

function parent() {
  const client = createSignIn(FAKE_SIGN_IN);
  opened.push(client);
  return client;
}

it("T3 minor 1: A's pending global logout cannot change B's notice or skip B's logout", async () => {
  const a = fake.addFamily("FAM-A");
  const b = fake.addFamily("FAM-B");
  const signIn = parent();
  const account = createAccount({
    signIn,
    googleReturn: null,
    goTo: () => Promise.resolve(),
    currentPath: () => "/home",
    reload: () => undefined,
  });
  async function enter(email: string) {
    expect(await signIn.checkCode(email, fake.code)).toBe("signed_in");
    await vi.waitFor(() => {
      expect(account.getState()).toMatchObject({ status: "ready", who: { email } });
    });
  }

  await enter(a);
  const release = fake.hold("POST /logout");
  const global = account.signOutEverywhere();
  await vi.waitFor(() => {
    expect(fake.operations()).toContain("POST /logout");
  });
  await account.signOut();
  expect(account.getState()).toEqual({ status: "nobody", notice: "others_unknown" });
  await enter(b);
  await account.signOut();
  const afterB = account.getState();
  release();
  expect(await global).toBe("done");
  expect.soft(afterB).toEqual({ status: "nobody" });
  await vi.waitFor(() => {
    expect(fake.seen).toContainEqual(expect.objectContaining({ operation: "POST /logout", email: b }));
  });
  expect(fake.seen.filter(({ operation }) => operation === "POST /logout").map(({ email }) => email))
    .toEqual([a, b]);
});

it("T3 nit 4: removing the attempt note alone refuses a late code before any tab message", async () => {
  vi.spyOn(BroadcastChannel.prototype, "postMessage").mockImplementation(() => undefined);
  const checking = parent();
  const leaving = parent();
  const release = fake.hold("POST /verify");
  const result = checking.checkCode(fake.addFamily("FAM-A"), fake.code);
  await vi.waitFor(() => {
    expect(fake.operations()).toContain("POST /verify");
  });
  const note = Object.keys(localStorage).find((key) => key.startsWith(ATTEMPT_STORAGE_PREFIX));
  expect(note).toBeDefined();
  await leaving.signOutHere(true);
  release();
  expect(await result).toBe("wrong");
  expect(localStorage.getItem(SIGN_IN_STORAGE_KEY)).toBeNull();
  expect(fake.operations()).toContain("POST /logout");
});

function staff() {
  const client = createSignIn(FAKE_SIGN_IN, "staff");
  opened.push(client);
  return client;
}

it("F07-S01: each sign-out preserves the other session and Google verifier", async () => {
  const family = parent();
  const review = staff();
  const a = fake.addFamily("FAM-A");
  const b = fake.addFamily("FAM-B");
  await family.checkCode(a, fake.code);
  await review.checkCode(b, fake.code);
  expect(await family.current()).toMatchObject({ email: a });
  expect(await review.current()).toMatchObject({ email: b });
  const address = new URL((await review.googleAddress()) ?? "");
  expect(address.searchParams.get("redirect_to")).toBe(window.location.origin + "/staff/");
  expect(address.searchParams.get("code_challenge")).toBeTruthy();
  const verifiers = () => Object.keys(localStorage).filter((key) => key.endsWith("-code-verifier"));
  const staffVerifiers = verifiers();
  expect(staffVerifiers.length).toBeGreaterThan(0);
  await family.googleAddress();
  expect(verifiers().length).toBeGreaterThan(staffVerifiers.length);
  await family.signOutHere(true);
  expect(await review.current()).toMatchObject({ email: b });
  expect(verifiers()).toEqual(staffVerifiers);
  await family.checkCode(a, fake.code);
  await review.signOutHere(true);
  expect(await family.current()).toMatchObject({ email: a });
});

it("F07-S01: leaving the family app does not cancel a staff attempt", async () => {
  const family = parent();
  const review = staff();
  const release = fake.hold("POST /verify");
  const result = review.checkCode(fake.addFamily("FAM-B"), fake.code);
  await vi.waitFor(() => {
    expect(fake.operations()).toContain("POST /verify");
  });
  await family.signOutHere(true);
  release();
  expect(await result).toBe("signed_in");
  expect(await family.current()).toBe("nobody");
});

it("F07-S01: staff tab events reach other staff tabs only", async () => {
  const family = parent();
  const review = staff();
  const listener = staff();
  const familyChange = vi.fn();
  const staffChange = vi.fn();
  family.onChange(familyChange);
  listener.onChange(staffChange);
  await review.signOutHere(true);
  await vi.waitFor(() => {
    expect(staffChange).toHaveBeenCalledWith({ kind: "signed_out", onPurpose: true });
  });
  expect(familyChange).not.toHaveBeenCalled();
});

it("F07-S01: staff codes require an existing user while parents can create accounts", async () => {
  await staff().sendCode(fake.addFamily("FAM-B"));
  await parent().sendCode(fake.addFamily("FAM-A"));
  const requests = fake.seen.filter(({ operation }) => operation === "POST /otp");
  expect(requests[0]?.body).toMatchObject({ create_user: false });
  expect(requests[1]?.body).toMatchObject({ create_user: true });
});
