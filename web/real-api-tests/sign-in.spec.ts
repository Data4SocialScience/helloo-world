import { expect, press, signInByCode, test, title } from "./real-api";

test("Google with a Gmail address signs in", async ({ page, real }) => {
  await page.goto("/sign-in");
  await press(page, "Continue with Google");
  await page.getByRole("link", { name: "Use parent-a@gmail" }).click();
  await expect(title(page, "Before you start")).toBeVisible();
  expect(real.answers).toContain("POST /api/account 201");
});

test("Google with another address is refused by the API, and the page says why", async ({
  page,
  real,
}) => {
  await page.goto("/sign-in");
  await press(page, "Continue with Google");
  await page.getByRole("link", { name: "Use fam-a@example.test" }).click();
  await expect(page.getByText("Google sign-in works with Gmail addresses.")).toBeVisible();
  expect(real.answers).toContain("GET /api/session 401");
  expect(real.answers.join()).not.toContain("/api/account");
});

test("a token that has run out is renewed, and the parent notices nothing", async ({
  page,
  real,
}) => {
  real.nextHasRunOut = true;
  await signInByCode(page, real.email("parent"));
  await expect(title(page, "Before you start")).toBeVisible();
  expect(real.answers).toContain("GET /api/session 401");
  expect(real.fake.operations().filter((one) => one === "POST /token")).toHaveLength(1);
});

test("a sign-in that can't be renewed asks the parent to sign in again", async ({ page, real }) => {
  real.nextHasRunOut = true;
  real.fake.refuseRenewal = true;
  await signInByCode(page, real.email("parent"));
  await expect(page.getByText("You've been signed out. Please sign in again.")).toBeVisible();
  expect(real.answers).toContain("GET /api/session 401");
  expect(real.answers.join()).not.toContain(" 200");
});
