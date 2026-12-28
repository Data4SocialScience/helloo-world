import { execFile } from "node:child_process";
import { expect, test as base, type BrowserContext, type Page, type Route } from "@playwright/test";
import { watchPage } from "../browser-tests/checks";
import type { Consent, Session } from "../src/api/api";
import { FAKE_SIGN_IN } from "../src/sign-in/settings.ts";
import { FakeServices, GMAIL } from "../src/test/fake.ts";

/** An access token's lifetime, and one that ran out an hour ago. */
const LIFETIME_S = 900;
const RUN_OUT_S = -3600;

type Method = "email_code" | "google";

interface SignInAnswer {
  access_token: string;
  refresh_token: string;
  user: { id: string; email: string };
}

/** A real signed token, from the backend's own test sign-in. */
function makeToken(user: string, method: Method, lifetime: number): Promise<string> {
  const [name = "", domain = ""] = user.split("@");
  const args = ["run", "--no-sync", "python", "-m", "testhooks.signin", "token"];
  args.push("--supabase-url", FAKE_SIGN_IN.address, "--method", method);
  // For our pretend Gmail, the backend's helper makes up a synthetic address itself.
  const isGmail = `@${domain}` === GMAIL;
  args.push("--user", name, ...(isGmail ? [] : ["--email", user]));
  args.push(`--lifetime=${String(lifetime)}`);
  return new Promise((resolve, reject) => {
    execFile("uv", args, { cwd: "../backend" }, (error, stdout) => {
      if (error) {
        reject(error);
      } else {
        resolve(stdout.trim());
      }
    });
  });
}

function subjectOf(token: string): string {
  const claims = (token.split(".")[1] ?? "").replaceAll("-", "+").replaceAll("_", "/");
  return (JSON.parse(atob(claims)) as { sub: string }).sub;
}

/**
 * The sign-in service for one test. Our fake plays the code and Google steps,
 * and every token it hands out is swapped for one the real API can check.
 * Nothing here answers for our API: those requests reach the real one.
 */
export class RealApi {
  readonly fake = new FakeServices();
  /** What our API answered, for example "PUT /api/consent/storage 409". */
  readonly answers: string[] = [];
  /** The next token handed out has run out already. */
  nextHasRunOut = false;
  /** Keeps this test's people apart from every other test's. */
  private readonly run = crypto.randomUUID().slice(0, 8);
  private readonly fakePasses = new Map<string, string>();
  private readonly methods = new Map<string, Method>();
  private latest = "";

  email(name: string): string {
    return `${name}-${this.run}@example.test`;
  }

  async connect(context: BrowserContext): Promise<void> {
    context.on("response", (response) => {
      const { pathname } = new URL(response.url());
      if (pathname.startsWith("/api/")) {
        const method = response.request().method();
        this.answers.push(`${method} ${pathname} ${String(response.status())}`);
      }
    });
    await context.route(`${FAKE_SIGN_IN.address}/**`, (route) => this.signIn(route));
  }

  private async signIn(route: Route): Promise<void> {
    const request = route.request();
    const headers = request.headers();
    const pass = (headers.authorization ?? "").replace(/^Bearer /, "");
    const answer = await this.fake.handle({
      method: request.method(),
      url: request.url(),
      headers: { ...headers, authorization: `Bearer ${this.fakePasses.get(pass) ?? pass}` },
      body: request.postData(),
    });
    if (!answer) {
      await route.abort("connectionrefused");
      return;
    }
    if (answer.status === 200 && /\/(token|verify)$/.test(new URL(request.url()).pathname)) {
      const body = await this.withRealToken(request.url(), request.postData(), answer.body);
      await route.fulfill({ ...answer, body });
      return;
    }
    await route.fulfill(answer);
  }

  private async withRealToken(url: string, asked: string | null, body: string): Promise<string> {
    const session = JSON.parse(body) as SignInAnswer;
    const oldKey = (JSON.parse(asked ?? "{}") as { refresh_token?: string }).refresh_token ?? "";
    const method = url.includes("grant_type=pkce")
      ? "google"
      : (this.methods.get(oldKey) ?? "email_code");
    const { email } = session.user;
    // The pretend Google page offers everyone the same people.
    const user = email.includes(this.run) ? email : email.replace("@", `-${this.run}@`);
    const token = await makeToken(user, method, this.nextHasRunOut ? RUN_OUT_S : LIFETIME_S);
    this.nextHasRunOut = false;
    this.fakePasses.set(token, session.access_token);
    this.methods.set(session.refresh_token, method);
    this.latest = token;
    const person = { ...session.user, id: subjectOf(token) };
    return JSON.stringify({ ...session, access_token: token, user: person });
  }

  /** Asks the API itself, past the page, as the parent who signed in last. */
  private async ask<T>(path: string): Promise<T> {
    const response = await fetch(`http://127.0.0.1:8000${path}`, {
      headers: { authorization: `Bearer ${this.latest}` },
    });
    expect(response.status, path).toBe(200);
    return (await response.json()) as T;
  }

  session = () => this.ask<Session>("/api/session");
  consent = () => this.ask<Consent>("/api/consent");
}

interface Fixtures {
  real: RealApi;
}

const SIGN_IN_PATHS = ["authorize", "logout", "otp", "token", "verify"].map(
  (path) => `${FAKE_SIGN_IN.address}/auth/v1/${path}`,
);

export const test = base.extend<Fixtures>({
  real: [
    async ({ context }, provide) => {
      const real = new RealApi();
      await real.connect(context);
      await provide(real);
    },
    { auto: true },
  ],
  page: async ({ page, baseURL }, provide) => {
    const problems = watchPage(page, baseURL, SIGN_IN_PATHS);
    await provide(page);
    expect(problems, "requests outside the app, and console errors").toEqual([]);
  },
});

export { expect };

export const title = (page: Page, name: string) => page.getByRole("heading", { level: 1, name });
export const press = (page: Page, name: string) => page.getByRole("button", { name }).click();

export async function signInByCode(page: Page, email: string): Promise<void> {
  await page.goto("/sign-in");
  await page.getByLabel("Email address").fill(email);
  await press(page, "Email me a code");
  await page.getByLabel("Code from the email").fill("123456");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

export async function agreeToAll(page: Page): Promise<void> {
  await expect(title(page, "Before you start")).toBeVisible();
  // The title is there before the server's items are.
  await page.getByRole("checkbox").first().waitFor();
  for (const box of await page.getByRole("checkbox").all()) {
    await box.check();
  }
  await press(page, "Agree and continue");
}

export async function choose(page: Page, choice: "Save my conversations" | "Don't save") {
  await page.getByRole("radio", { name: choice }).check();
  await press(page, "Continue");
}
