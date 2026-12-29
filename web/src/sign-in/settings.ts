// The two build settings for signing in, and what a build may hold. There are
// no defaults: sign-in-settings.plugin.ts stops a build without them.

export interface SignInSettings {
  /** The sign-in service's own address, for example https://project.supabase.co */
  address: string;
  /** Its publishable key, which is made to be public. */
  key: string;
}

/** Where Supabase's client keeps the sign-in in the browser. Nothing else uses it. */
export const SIGN_IN_STORAGE_KEY = "parvarish-sign-in";

/** Starts the name of the note that each sign-in keeps while it is being checked. */
export const ATTEMPT_STORAGE_PREFIX = "parvarish-attempt-";

/** For the test version only. No service answers here and the key opens nothing. */
export const FAKE_SIGN_IN: SignInSettings = {
  address: "http://127.0.0.1:9999",
  key: "sb_publishable_FAKE_for_tests_only",
};

const LOCAL_OR_RESERVED = /(^|\.)(localhost|local|test|example|invalid|internal)$|^[\d.]+$|^\[/;

/** Why these settings may not be built; empty when they may. */
export function signInSettingProblems(
  { address, key }: Partial<SignInSettings>,
  isRelease: boolean,
): string[] {
  const problems: string[] = [];
  if (!address) {
    problems.push("VITE_SIGN_IN_ADDRESS is missing");
  } else if (!URL.canParse(address) || new URL(address).origin !== address) {
    problems.push("VITE_SIGN_IN_ADDRESS is not a plain address such as https://name.example");
  } else if (isRelease) {
    const { protocol, hostname } = new URL(address);
    if (protocol !== "https:" || LOCAL_OR_RESERVED.test(hostname)) {
      problems.push("VITE_SIGN_IN_ADDRESS is a fake or local address");
    }
  }
  if (!key) {
    problems.push("VITE_SIGN_IN_KEY is missing");
  } else if (!key.startsWith("sb_publishable_")) {
    // A secret key in the page would open every family's records.
    problems.push("VITE_SIGN_IN_KEY is not a publishable key");
  } else if (isRelease && /fake|test|example/i.test(key)) {
    problems.push("VITE_SIGN_IN_KEY is a fake key");
  }
  return problems;
}
