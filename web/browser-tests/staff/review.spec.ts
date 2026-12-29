import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { connect } from "../fake-services";
import { openAs } from "../fake-services";

test("F07-AC01 parent and denied staff entry never load the workspace", async ({
  page,
  context,
  baseURL,
}) => {
  const requests: string[] = [];
  page.on("request", (request) => requests.push(request.url()));
  const fake = await connect(context, baseURL ?? "");
  await openAs(page, fake, "parent@example.invalid", "/");
  await expect(page.locator("h1")).toBeVisible();
  expect(requests.some((url) => url.includes("/api/admin/"))).toBe(false);
  await context.route("**/api/admin/**", (route) =>
    route.fulfill({ status: 403, json: { code: "not_allowed" } }),
  );
  await page.goto("/staff/");
  await expect(page.getByLabel("Email address")).toBeVisible();
  await page.getByLabel("Email address").fill("parent@example.invalid");
  await page.getByRole("button", { name: "Send code" }).click();
  await page.getByLabel("Email code").fill("123456");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByText("Access unavailable.")).toBeVisible();
  expect(requests.some((url) => url.includes("/assets/workspace"))).toBe(false);
});

test("F07-AC03 AC04 AC05 AC16 AC21 AX-01 AX-04 review at 320px", async ({ page, context, baseURL }) => {
  await connect(context, baseURL ?? "");
  const { practice } = await import("./practice");
  await practice(context);
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/staff/");
  await page.getByLabel("Email address").fill("review@example.invalid");
  await page.getByRole("button", { name: "Send code" }).click();
  await page.getByLabel("Email code").fill("123456");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  await button("Amber").click();
  await expect(page.getByText("Population A", { exact: false }).first()).toBeVisible();
  await button("Compare versions").click();
  await expect(page.getByText("Earlier wording", { exact: false }).first()).toBeVisible();
  await expect(page.evaluate(() => document.documentElement.scrollWidth)).resolves.toBe(320);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await button("Request changes").click();
  await page.getByLabel("Reason").fill("Practice correction");
  await button("Request changes for version 2").click();
  await expect(page.getByText("Practice correction", { exact: true }).first()).toBeAttached();
  await button("Back to list").click();
  await button("Indigo").click();
  await expect(page.getByText(/helped write/).first()).toBeVisible();
  await expect(button("Approve")).toHaveCount(0);
  await button("Back to list").click();
  await button("Cedar").click();
  await expect(page.getByText(/2 open concerns/)).toBeVisible();
  await expect(button("Approve")).toHaveCount(0);
});
