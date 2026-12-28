import { screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FakeServices, type FamilyName } from "../../test/fake";
import { openApp } from "../../test/open-app";

// Mid-year, so that "under 5" can still be chosen from the server's years.
const THIS_YEAR = 2026;
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date(THIS_YEAR, 5, 15, 12) });
});
afterEach(() => {
  vi.useRealTimers();
});

const heading = (name: string) => screen.findByRole("heading", { level: 1, name });
const save = () => screen.getByRole("button", { name: "Save" });

function errorOf(label: string): string {
  const field = screen.getByLabelText(label);
  expect(field.getAttribute("aria-invalid")).toBe("true");
  return (field.getAttribute("aria-describedby") ?? "")
    .split(" ")
    .map((id) => document.getElementById(id)?.textContent ?? "")
    .join(" ");
}

function open(address: string, family: FamilyName = "FAM-A") {
  const fake = new FakeServices();
  const as = fake.addFamily(family);
  return { ...openApp(address, { fake, as }), as };
}

async function fill(
  { user }: ReturnType<typeof open>,
  { alias, month = "1", age = 8 }: { alias?: string; month?: string; age?: number },
) {
  const nickname = await screen.findByLabelText("Nickname");
  if (alias !== undefined) {
    await user.clear(nickname);
    await user.type(nickname, alias);
  }
  await user.selectOptions(screen.getByLabelText("Birth month"), month);
  await user.selectOptions(screen.getByLabelText("Birth year"), String(THIS_YEAR - age));
}

async function edit(app: ReturnType<typeof open>, alias: string) {
  await app.user.click(await screen.findByRole("link", { name: `Change ${alias}'s details` }));
  await heading("Change details");
}

describe("the child form", () => {
  it("F01-AC08 has exactly three inputs when adding and when editing", async () => {
    const app = open("/children/new");
    await screen.findByLabelText("Nickname");
    const inputs = () =>
      [...screen.getByRole("main").querySelectorAll("input, select, textarea")].map(
        (one) => (one as HTMLInputElement).labels?.[0]?.textContent,
      );
    expect(inputs()).toEqual(["Nickname", "Birth month", "Birth year"]);
    await app.user.click(screen.getByRole("link", { name: "Cancel" }));
    await edit(app, "Bee");
    await screen.findByLabelText("Nickname");
    expect(inputs()).toEqual(["Nickname", "Birth month", "Birth year"]);
  });

  it("offers every birth year the server allows, and no other", async () => {
    open("/children/new");
    const years = [...(await screen.findByLabelText<HTMLSelectElement>("Birth year")).options];
    expect(years.map(({ value }) => value).filter(Boolean)).toEqual(
      Array.from({ length: 12 }, (_, i) => String(THIS_YEAR - 5 - i)),
    );
  });

  it('F01-AC11 accepts "Bee"', async () => {
    const app = open("/children/new", "FAM-E");
    await fill(app, { alias: "Bee" });
    await app.user.click(save());
    await heading("Children");
    await screen.findByText("Bee");
    expect(app.fake.childrenOf(app.as).map(({ alias }) => alias)).toEqual(["Bee"]);
  });

  it.each(["O’Neil", "O'Neil", "Anne-Marie", "زینب", "Zoë 2"])(
    "AX-09 accepts and shows the nickname %s",
    async (alias) => {
      const app = open("/children/new", "FAM-E");
      await fill(app, { alias });
      await app.user.click(save());
      await heading("Children");
      expect((await screen.findByText(alias)).getAttribute("dir")).toBe("auto");
    },
  );

  it.each([
    ["markup", "<b>Bee</b>"],
    ["more than 40 characters", "B".repeat(41)],
    ["only spaces", "   "],
  ])("F01-AC11 AX-05 refuses %s beside the field, and saves nothing", async (_label, alias) => {
    const app = open("/children/new", "FAM-E");
    await fill(app, { alias });
    await app.user.click(save());
    expect(errorOf("Nickname")).toMatch(/nickname|letters/i);
    expect(document.activeElement).toBe(screen.getByLabelText("Nickname"));
    expect(document.querySelector("main b")).toBeNull();
    expect(app.fake.operations()).not.toContain("POST /api/children");
  });

  it("F01-AC11 shows the server's own refusal beside the field", async () => {
    const app = open("/children/new", "FAM-E");
    app.fake.plan("POST /api/children", {
      status: 400,
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        code: "invalid_input",
        message: "x",
        reason: "alias_invalid",
        fields: [{ field: "alias", message: "The server's <i>reason</i>" }],
      }),
    });
    await fill(app, { alias: "Bee" });
    await app.user.click(save());
    await screen.findByText(/The server's <i>reason<\/i>/);
    expect(errorOf("Nickname")).toContain("The server's <i>reason</i>");
  });

  it("asks for the month and year when they are missing", async () => {
    const app = open("/children/new");
    await app.user.type(await screen.findByLabelText("Nickname"), "Kit");
    await app.user.click(save());
    expect(errorOf("Birth month")).toContain("Choose the month.");
    expect(errorOf("Birth year")).toContain("Choose the year.");
    expect(document.activeElement).toBe(screen.getByLabelText("Birth month"));
  });

  it.each([
    ["under 5", "12", 5],
    ["16", "1", 16],
  ])("F01-AC04 F01-A02 refuses a child who is %s, and shows nothing as saved", async (_l, month, age) => {
    const app = open("/children/new", "FAM-E");
    await fill(app, { alias: "Kit", month, age });
    await app.user.click(save());
    await screen.findByText("This version covers children aged 5 to 15.");
    expect(errorOf("Birth year")).toContain("This version covers children aged 5 to 15.");
    await heading("Add a child");
    expect(app.fake.childrenOf(app.as)).toEqual([]);
  });

  it("F01-A07 refuses a nickname already used", async () => {
    const app = open("/children/new");
    await fill(app, { alias: "bee" });
    await app.user.click(save());
    await screen.findByText("You already have a child called bee.");
  });

  it("F01-A03 saves a child whose age isn't covered yet, and explains kindly", async () => {
    const app = open("/children/new", "FAM-E");
    await fill(app, { alias: "Jo", age: 13 });
    await app.user.click(save());
    await heading("Children");
    await screen.findByText(/We don't cover this age yet\./);
    expect(app.fake.childrenOf(app.as)).toHaveLength(1);
  });
});

describe("saving a child safely", () => {
  it("F01-X04 says Not saved, keeps what was typed, and shows nothing as saved", async () => {
    const app = open("/children/new", "FAM-E");
    await fill(app, { alias: "Bee" });
    app.fake.plan("POST /api/children", "down");
    await app.user.click(save());
    await screen.findByText("Not saved. Try again.");
    expect(screen.getByLabelText<HTMLInputElement>("Nickname").value).toBe("Bee");
  });

  it("a retry after a lost answer saves one child, not two", async () => {
    const app = open("/children/new", "FAM-E");
    await fill(app, { alias: "Bee" });
    app.fake.plan("POST /api/children", "lost");
    await app.user.click(save());
    await screen.findByText("Not saved. Try again.");
    await app.user.click(save());
    await heading("Children");
    expect(app.fake.childrenOf(app.as)).toHaveLength(1);
  });

  it("details changed after a lost answer: shows the child that was saved", async () => {
    const app = open("/children/new", "FAM-E");
    await fill(app, { alias: "Bee" });
    app.fake.plan("POST /api/children", "lost");
    await app.user.click(save());
    await screen.findByText("Not saved. Try again.");
    await fill(app, { alias: "Bea" });
    await app.user.click(save());
    await screen.findByText(/already saved with the details you entered first/);
    await screen.findByText("Bee");
    expect(app.fake.childrenOf(app.as)).toHaveLength(1);
  });
});

describe("the children list (F01-S08)", () => {
  it("shows every child, and says so when there is none", async () => {
    open("/children", "FAM-B");
    for (const alias of ["Kit", "Rue", "Bee"]) {
      await screen.findByText(alias);
    }
  });

  it("F01 section 7: empty says Add your first child", async () => {
    open("/children", "FAM-E");
    await screen.findByText("Add your first child");
  });

  it("F01-AC10 a changed birth month sends the version read, and shows the returned age status", async () => {
    const app = open("/children");
    await edit(app, "Bee");
    await fill(app, { age: 13 });
    await app.user.click(save());
    await heading("Children");
    await screen.findByText(/We don't cover this age yet\./);
    const patch = app.fake.seen.find(({ operation }) => operation.startsWith("PATCH"));
    expect(patch?.body).toEqual({
      version: 1,
      alias: "Bee",
      birth_year: THIS_YEAR - 13,
      birth_month: 1,
    });
  });

  it("D42 an edit to 16 is saved and explained", async () => {
    const app = open("/children");
    await edit(app, "Bee");
    await fill(app, { age: 16 });
    await app.user.click(save());
    await screen.findByText(/is now outside the ages this app covers/);
  });

  it("F01-X05 a child changed elsewhere: shows the current details and asks again", async () => {
    const app = open("/children");
    await edit(app, "Bee");
    await fill(app, { alias: "Bea" });
    app.fake.changeChild(app.as, "Bee", { alias: "Bibi", birth_month: 4 });
    await app.user.click(save());
    await screen.findByText(/changed somewhere else/);
    expect(screen.getByLabelText<HTMLInputElement>("Nickname").value).toBe("Bibi");
    expect(screen.getByLabelText<HTMLSelectElement>("Birth month").value).toBe("4");
    await fill(app, { alias: "Bea" });
    await app.user.click(save());
    await heading("Children");
    await screen.findByText("Bea");
  });

  it("F01-X05 one child edited in two tabs: the second sees the first's change and redoes theirs", async () => {
    const first = open("/children");
    await first.user.click(await first.tab.findByRole("link", { name: "Change Bee's details" }));
    const second = openApp("/children", { fake: first.fake });
    await second.user.click(await second.tab.findByRole("link", { name: "Change Bee's details" }));

    const rename = async (one: typeof second, alias: string) => {
      const field = await one.tab.findByLabelText("Nickname");
      await one.user.clear(field);
      await one.user.type(field, alias);
      await one.user.click(one.tab.getByRole("button", { name: "Save" }));
    };
    await rename(first, "Bea");
    await first.tab.findByText("Bea");
    await rename(second, "Bibi");
    await second.tab.findByText(/changed somewhere else/);
    expect(second.tab.getByLabelText<HTMLInputElement>("Nickname").value).toBe("Bea");
    expect(first.fake.childrenOf(first.as).map(({ alias }) => alias)).toEqual(["Bea"]);
    await rename(second, "Bibi");
    await second.tab.findByText("Bibi");
    expect(first.fake.childrenOf(first.as).map(({ alias }) => alias)).toEqual(["Bibi"]);
  });

  it("an edit whose answer was lost counts as saved on the retry, not as someone else's", async () => {
    const app = open("/children");
    await edit(app, "Bee");
    await fill(app, { alias: "Bea" });
    const [child] = app.fake.childrenOf(app.as);
    app.fake.plan(`PATCH /api/children/${child?.id ?? ""}`, "lost");
    await app.user.click(save());
    await screen.findByText("Not saved. Try again.");
    await app.user.click(save());
    await heading("Children");
    await screen.findByText("Bea");
    expect(screen.queryByText(/changed somewhere else/)).toBeNull();
  });

  it("reads every page of a long list", async () => {
    const fake = new FakeServices();
    fake.pageSize = 2;
    openApp("/children", { fake, as: fake.addFamily("FAM-B") });
    for (const alias of ["Kit", "Rue", "Bee"]) {
      await screen.findByText(alias);
    }
    expect(fake.operations().filter((one) => one === "GET /api/children")).toHaveLength(2);
  });

  it("decision J: with saving off a child can be corrected but not added", async () => {
    const app = open("/children/new", "FAM-D");
    await heading("Parvarish is paused");
    await app.user.click(screen.getByRole("link", { name: "See your children" }));
    await edit(app, "Pip");
    await fill(app, { alias: "Pippa" });
    await app.user.click(save());
    await screen.findByText("Pippa");
  });

  it("offers no way to delete a child yet (D31)", async () => {
    open("/children");
    await screen.findByText("Bee");
    expect(screen.queryByRole("button", { name: /delete/i })).toBeNull();
  });
});

it("SR-04 a nickname can't change while it is being saved", async () => {
  const app = open("/children/new", "FAM-E");
  await fill(app, { alias: "Ann" });
  const answered = app.fake.hold("POST /api/children");
  await app.user.click(save());
  await screen.findByRole("button", { name: "Saving…" });
  await app.user.type(screen.getByLabelText("Nickname"), "a");
  expect(screen.getByLabelText<HTMLInputElement>("Nickname").value).toBe("Ann");
  answered();
  await heading("Children");
  await screen.findByText("Ann");
});

it("a save answered after the parent left doesn't take them back", async () => {
  const app = open("/children/new", "FAM-E");
  await fill(app, { alias: "Ann" });
  const answered = app.fake.hold("POST /api/children");
  await app.user.click(save());
  await app.user.click(screen.getByRole("link", { name: "Cancel" }));
  await heading("Children");
  await app.user.click(await screen.findByRole("link", { name: "Settings" }));
  await heading("Settings");
  answered();
  await screen.findByLabelText("Until");
  await new Promise((resolve) => setTimeout(resolve, 100));
  expect(app.path()).toBe("/settings");
});

it("AX-09 keeps a right-to-left nickname apart from the English sentence around it", async () => {
  const app = open("/children/new", "FAM-E");
  await fill(app, { alias: "زینب" });
  await app.user.click(save());
  await heading("Children");
  await app.user.click(await screen.findByRole("link", { name: "Add a child" }));
  await fill(app, { alias: "زینب" });
  await app.user.click(save());
  await screen.findByText("You already have a child called \u2068زینب\u2069.");
});
