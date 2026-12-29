import type { Session } from "../src/api/api";
import { expect, fillChild, press, test, title } from "./real-api";

const YEAR = new Date().getFullYear();

test("adding and correcting children, with ages not covered yet", async ({ page, real }) => {
  await real.signedUp(page, "/children");
  await expect(page.getByText("Add your first child")).toBeVisible();
  await page.getByRole("link", { name: "Add a child" }).click();
  await fillChild(page, "Zoë-Ann O'Neil", 1, YEAR - 13);
  await press(page, "Save");
  await expect(page.getByText("Zoë-Ann O'Neil")).toBeVisible();
  await expect(page.getByText("We don't cover this age yet")).toBeVisible();

  await page.getByRole("link", { name: "Change Zoë-Ann O'Neil's details" }).click();
  await page.getByLabel("Birth year").selectOption(String(YEAR - 10));
  await press(page, "Save");
  await expect(title(page, "Children")).toBeVisible();
  await expect(page.getByText(`Born January ${String(YEAR - 10)}`)).toBeVisible();
  await expect(page.getByText("We don't cover this age yet")).toHaveCount(0);
  expect(await real.children()).toMatchObject([
    { alias: "Zoë-Ann O'Neil", birth_year: YEAR - 10, coverage: "covered", version: 2 },
  ]);
});

test("the API's refusals appear beside the right field", async ({ page, context, real }) => {
  // The form offers only years that fit. Offer one more, so that the API must say no.
  await context.route("**/api/session", async (route) => {
    const response = await route.fetch();
    const session = (await response.json()) as Session;
    session.limits.birth_year_max += 1;
    await route.fulfill({ response, json: session });
  });
  await real.signedUp(page, "/children/new", [["Bee", 8]]);
  const nickname = page.getByLabel("Nickname");

  await fillChild(page, "bee", 1, YEAR - 8);
  await press(page, "Save");
  await expect(nickname).toHaveAccessibleDescription(/You already have a child called bee\./);
  expect(real.answers).toContain("POST /api/children 409");

  // Our form lets this hidden character through; the server does not.
  await nickname.fill("Kit\uFE0F");
  await press(page, "Save");
  await expect(nickname).toHaveAccessibleDescription(/letters, numbers, spaces, hyphens/);

  await nickname.fill("Kit");
  const { limits } = await real.session();
  await fillChild(page, "Kit", 12, limits.birth_year_max + 1);
  await press(page, "Save");
  await expect(page.getByLabel("Birth year")).toHaveAccessibleDescription(
    /This version covers children aged 5 to 15\./,
  );
  expect((await real.children()).map(({ alias }) => alias)).toEqual(["Bee"]);
});

test("F01-X05 a child changed on another device is shown, never overwritten", async ({
  page,
  real,
}) => {
  await real.signedUp(page, "/children", [["Bee", 8]]);
  await page.getByRole("link", { name: "Change Bee's details" }).click();
  await page.getByLabel("Nickname").fill("Mine");
  const [child] = await real.children();
  const elsewhere = { version: child?.version, alias: "Theirs" };
  expect((await real.send("PATCH", `/api/children/${child?.id ?? ""}`, elsewhere)).status).toBe(200);

  await press(page, "Save");
  await expect(page.getByText("This was changed somewhere else.")).toBeVisible();
  await expect(page.getByLabel("Nickname")).toHaveValue("Theirs");
  expect((await real.children()).map(({ alias }) => alias)).toEqual(["Theirs"]);

  await page.getByLabel("Nickname").fill("Mine");
  await press(page, "Save");
  await expect(page.getByText("Mine", { exact: true })).toBeVisible();
});

for (const { name, second, news } of [
  { name: "the same details", second: "Bee", news: "Saved." },
  { name: "other details", second: "Kit", news: "This child was already saved" },
]) {
  test(`a lost answer, then ${name}: one child, never two`, async ({ page, context, real }) => {
    await real.signedUp(page, "/children/new");
    await context.route(
      "**/api/children",
      async (route) => {
        await route.fetch();
        await route.abort("connectionreset");
      },
      { times: 1 },
    );
    await fillChild(page, "Bee", 1, YEAR - 8);
    await press(page, "Save");
    await expect(page.getByText("Not saved. Try again.")).toBeVisible();
    await page.getByLabel("Nickname").fill(second);
    await press(page, "Save");
    await expect(title(page, "Children")).toBeVisible();
    await expect(page.getByText(news)).toBeVisible();
    expect((await real.children()).map(({ alias }) => alias)).toEqual(["Bee"]);
  });
}

test("more children than one answer holds are all listed", async ({ page, real }) => {
  const many = Array.from({ length: 101 }, (_, i): [string, number] => [`Child ${String(i)}`, 8]);
  await real.signedUp(page, "/children", many);
  await expect(page.getByRole("link", { name: /^Change Child \d+'s details$/ })).toHaveCount(101);
  await expect(page.getByText("Child 100", { exact: true })).toBeVisible();
});
