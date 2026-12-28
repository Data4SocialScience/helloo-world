import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { emailOf, FakeServices } from "../../test/fake";
import { openApp } from "../../test/open-app";

const heading = (name: string) => screen.findByRole("heading", { level: 1, name });
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const describedBy = (field: HTMLElement) =>
  (field.getAttribute("aria-describedby") ?? "")
    .split(" ")
    .map((id) => document.getElementById(id)?.textContent ?? "")
    .join(" ");

function openAt(step: "consent" | "storage" | "preferences" | "child", address = "/") {
  const fake = new FakeServices();
  const as = fake.addFamily("FAM-A", step);
  return { ...openApp(address, { fake, as }), as };
}

describe("step 1, before you start (F01-S02)", () => {
  it("F01-AC01 a parent without recorded consent sees the consent screen from any page", async () => {
    openAt("consent", "/children");
    await heading("Before you start");
    expect(screen.getByText("Step 1 of 4")).toBeDefined();
  });

  it("F01-AC01 a consent_required refusal on an open page shows the consent screen", async () => {
    const fake = new FakeServices();
    const app = openApp("/home", { fake, as: fake.addFamily("FAM-A") });
    await heading("You're ready");
    fake.changeWording("provider_notice");
    await app.user.click(screen.getByRole("link", { name: "See your children" }));
    await heading("Before you start");
  });

  it("shows each item from the server beside its own unticked box", async () => {
    openAt("consent");
    const boxes = await screen.findAllByRole<HTMLInputElement>("checkbox");
    expect(boxes.map(({ checked }) => checked)).toEqual([false, false, false]);
    expect(screen.getByLabelText(/POLICY_COPY: PROVIDER_NOTICE/)).toBeDefined();
  });

  it("shows which email signed in, and can sign in differently", async () => {
    const { user, as } = openAt("consent");
    await heading("Before you start");
    expect(screen.getByText(as)).toBeDefined();
    await user.click(button("Use a different sign-in"));
    await heading("Sign in or create an account");
    expect(localStorage).toHaveLength(0);
  });

  it("AX-05 names each box still to tick, and records nothing", async () => {
    const { user, fake } = openAt("consent");
    const [first] = await screen.findAllByRole("checkbox");
    await user.click(first as HTMLElement);
    await user.click(button("Agree and continue"));
    const [, second, third] = screen.getAllByRole("checkbox");
    expect(describedBy(second as HTMLElement)).toContain("Please tick this to continue.");
    expect(describedBy(third as HTMLElement)).toContain("Please tick this to continue.");
    expect(document.activeElement).toBe(second);
    expect(fake.operations()).not.toContain("POST /api/consent/items");
  });

  it("records agreement with the version of the words shown, then asks about saving", async () => {
    const { user, fake } = openAt("consent");
    for (const box of await screen.findAllByRole("checkbox")) {
      await user.click(box);
    }
    await user.click(button("Agree and continue"));
    await heading("Saving your conversations");
    const [body] = fake.bodiesOf("POST /api/consent/items") as { items: object[] }[];
    expect(body?.items).toHaveLength(3);
    expect(body?.items[0]).toEqual({
      key: "adult_caregiver",
      text_version: expect.stringMatching(/^[0-9a-f]{64}$/) as string,
    });
  });

  it("shows the new words, unticked, when they changed while the parent was reading", async () => {
    const { user, fake } = openAt("consent");
    for (const box of await screen.findAllByRole("checkbox")) {
      await user.click(box);
    }
    fake.changeWording("provider_notice");
    await user.click(button("Agree and continue"));
    await screen.findByText("The wording has just changed. Please read it again.");
    expect(screen.getByLabelText(/PROVIDER_NOTICE.*changed 1/)).toBeDefined();
    for (const box of screen.getAllByRole<HTMLInputElement>("checkbox")) {
      expect(box.checked).toBe(false);
    }
  });

  it("asks again only for wording that changed later, and says nothing was deleted", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    fake.changeWording("not_medical");
    const app = openApp("/", { fake, as });
    await heading("Before you start");
    await screen.findByText(/Nothing has been deleted/);
    expect(screen.getAllByRole("checkbox")).toHaveLength(1);
    await app.user.click(screen.getByRole("checkbox"));
    await app.user.click(button("Agree and continue"));
    await heading("You're ready");
  });

  it("a parent who doesn't agree can only sign out or go back; deleting isn't available yet", async () => {
    const { user, fake } = openAt("consent");
    await screen.findAllByRole("checkbox");
    await user.click(button("I don't agree"));
    await heading("You can't continue without agreeing");
    expect(screen.getByText(/isn't available in this test version/)).toBeDefined();
    expect(fake.operations()).not.toContain("POST /api/consent/items");
    await user.click(button("Go back and read again"));
    await heading("Before you start");
  });

  it("agreement whose answer was lost can simply be sent again", async () => {
    const { user, fake } = openAt("consent");
    for (const box of await screen.findAllByRole("checkbox")) {
      await user.click(box);
    }
    fake.plan("POST /api/consent/items", "lost");
    await user.click(button("Agree and continue"));
    await screen.findByText("Not saved. Try again.");
    await user.click(button("Agree and continue"));
    await heading("Saving your conversations");
  });

  it("F01-X04 a failed save stays on the step", async () => {
    const { user, fake } = openAt("consent");
    for (const box of await screen.findAllByRole("checkbox")) {
      await user.click(box);
    }
    fake.plan("POST /api/consent/items", "down");
    await user.click(button("Agree and continue"));
    await screen.findByText("Not saved. Try again.");
    await heading("Before you start");
  });
});

describe("step 2, saving (F01-S03)", () => {
  const choice = (name: RegExp) => screen.findByRole<HTMLInputElement>("radio", { name });

  it("F01-AC02 neither choice is selected, and Continue waits for one", async () => {
    const { user } = openAt("storage");
    const on = await choice(/^Save/);
    const off = await choice(/^Don't save/);
    expect([on.checked, off.checked]).toEqual([false, false]);
    expect(button("Continue").disabled).toBe(true);
    await user.click(off);
    expect(button("Continue").disabled).toBe(false);
  });

  it("F01-AC03 F01-AC13 the choice not to save says what is kept and that the app stops", async () => {
    openAt("storage");
    const off = await choice(/^Don't save/);
    const words = describedBy(off);
    expect(words).toContain("The app stops until saving is on again");
    for (const kept of ["the account", "any child profile", "the consent record", "safety event"]) {
      expect(words).toContain(kept);
    }
    expect(words).toContain("until you delete them");
    const page = screen.getByRole("main").textContent;
    expect(page).not.toMatch(/nothing is kept|anonymous/i);
  });

  it("shows how long messages are kept, from the server", async () => {
    openAt("storage");
    expect(describedBy(await choice(/^Save/))).toContain("12 months");
  });

  it("F01-AC06 a parent who agreed and left comes back to this step, not to consent", async () => {
    const { fake } = openAt("storage");
    await heading("Saving your conversations");
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(fake.operations()).not.toContain("POST /api/consent/items");
  });

  it.each(["down", "lost"] as const)(
    "F01-AC09 a save that fails (%s) leaves the step not completed",
    async (failure) => {
      const { user, fake } = openAt("storage");
      await user.click(await choice(/^Save/));
      fake.plan("PUT /api/consent/storage", failure);
      await user.click(button("Continue"));
      await screen.findByText("Not saved. Try again.");
      await heading("Saving your conversations");
      expect((await choice(/^Save/)).checked).toBe(true);
    },
  );

  it("sends the words' version and no earlier version, and goes on to step 3", async () => {
    const { user, fake, as } = openAt("storage");
    await user.click(await choice(/^Save/));
    await user.click(button("Continue"));
    await heading("Your preferences");
    expect(fake.storageOf(as)).toBe(true);
    expect(fake.bodiesOf("PUT /api/consent/storage")).toEqual([
      {
        storage_on: true,
        version: null,
        text_version: expect.stringMatching(/^[0-9a-f]{64}$/) as string,
      },
    ]);
  });

  it("after a lost answer, shows the choice as it now stands and asks again", async () => {
    const { user, fake } = openAt("storage");
    await user.click(await choice(/^Save/));
    fake.plan("PUT /api/consent/storage", "lost");
    await user.click(button("Continue"));
    await screen.findByText("Not saved. Try again.");
    await user.click(button("Continue"));
    // The first try was saved after all, so the server moves the parent on.
    await heading("Your preferences");
  });

  it("asks again when the saving words changed, with nothing preselected", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    fake.changeWording("storage");
    openApp("/children", { fake, as });
    await heading("Saving your conversations");
    await screen.findByText(/Nothing has been deleted/);
    expect((await choice(/^Save/)).checked).toBe(false);
    expect((await choice(/^Don't save/)).checked).toBe(false);
  });
});

describe("paused (saving is off)", () => {
  it("choosing not to save stops the app and says so", async () => {
    const { user } = openAt("storage");
    await user.click(await screen.findByRole("radio", { name: /^Don't save/ }));
    await user.click(button("Continue"));
    await heading("Parvarish is paused");
    expect(screen.getByText("Saving is off, so Parvarish has stopped.")).toBeDefined();
  });

  it("wins over whatever step comes next, on every address", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-D", "preferences");
    openApp("/start/preferences", { fake, as });
    await heading("Parvarish is paused");
  });

  it("offers saving again, the children, urgent help and signing out, and no new child", async () => {
    const fake = new FakeServices();
    const app = openApp("/", { fake, as: fake.addFamily("FAM-D") });
    await heading("Parvarish is paused");
    expect(button("Sign out")).toBeDefined();
    await app.user.click(screen.getByText("Urgent help"));
    expect(screen.getByText("[REVIEWER_COPY: URGENT_HELP_CARD]")).toBeDefined();
    await app.user.click(screen.getByRole("link", { name: "See your children" }));
    await screen.findByText("Pip");
    expect(screen.queryByRole("link", { name: "Add a child" })).toBeNull();
  });

  it("turning saving on asks the same question, with nothing preselected", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-D");
    const app = openApp("/paused", { fake, as });
    await app.user.click(await screen.findByRole("link", { name: "Turn saving on" }));
    const on = await screen.findByRole<HTMLInputElement>("radio", { name: /^Save/ });
    expect(on.checked).toBe(false);
    await app.user.click(on);
    await app.user.click(button("Continue"));
    await heading("You're ready");
    expect(fake.bodiesOf("PUT /api/consent/storage")).toEqual([
      expect.objectContaining({ storage_on: true, version: 1 }),
    ]);
  });
});

describe("step 3, preferences (F01-S04)", () => {
  it("F01-AC07 sends no country when none was chosen, and guesses none", async () => {
    const { user, fake } = openAt("preferences");
    const country = await screen.findByLabelText<HTMLSelectElement>(/^Country/);
    expect(country.value).toBe("");
    await user.click(button("Save and continue"));
    await heading("Add a child");
    expect(fake.bodiesOf("PUT /api/settings")).toEqual([
      {
        country: null,
        checkins_on: true,
        prompt_hours: { start: "09:00", end: "20:00" },
        time_zone: "Asia/Karachi",
        version: 1,
      },
    ]);
  });

  it("skipping keeps the defaults and is remembered", async () => {
    const { user, fake } = openAt("preferences");
    await heading("Your preferences");
    await user.click(await screen.findByRole("button", { name: "Skip for now" }));
    await heading("Add a child");
    expect(fake.bodiesOf("POST /api/onboarding/skip")).toEqual([{ step: "preferences" }]);
    expect(fake.operations()).not.toContain("PUT /api/settings");
  });

  it("AX-05 refuses hours that end before they start, linked to the field", async () => {
    const { user, fake } = openAt("preferences");
    const end = await screen.findByLabelText<HTMLInputElement>("Until");
    await user.clear(end);
    await user.type(end, "08:00");
    await user.click(button("Save and continue"));
    expect(describedBy(end)).toContain("Choose an end time later than the start time.");
    expect(document.activeElement).toBe(end);
    expect(fake.operations()).not.toContain("PUT /api/settings");
  });

  it("F01-A04 says when a country has no verified contacts yet", async () => {
    const { user } = openAt("preferences");
    await user.selectOptions(await screen.findByLabelText(/^Country/), "GB");
    await user.click(button("Save and continue"));
    await screen.findByText("We don't have verified contacts for United Kingdom yet.");
    await user.click(button("Continue"));
    await heading("Add a child");
  });

  it("F01-X05 settings changed elsewhere: shows the current ones and asks again", async () => {
    const { user, fake } = openAt("preferences");
    await screen.findByLabelText(/^Country/);
    const other = openApp("/start/preferences", { fake });
    await other.user.click(await other.tab.findByLabelText(/check-ins/i));
    await other.user.click(other.tab.getByRole("button", { name: "Save and continue" }));
    await other.tab.findByRole("heading", { level: 1, name: "Add a child" });
    other.container.remove();
    await user.click(button("Save and continue"));
    await screen.findByText(/changed somewhere else/);
    expect(screen.getByLabelText<HTMLInputElement>(/check-ins/i).checked).toBe(false);
  });
});

describe("step 4 and ready (F01-S05, S06)", () => {
  it("F01-A05 skipping a child ends on the ready page, which offers adding one", async () => {
    const { user, fake } = openAt("child");
    await user.click(await screen.findByRole("button", { name: "Skip for now" }));
    await heading("You're ready");
    expect(screen.getByText("Add a child to get guidance")).toBeDefined();
    expect(fake.bodiesOf("POST /api/onboarding/skip")).toEqual([{ step: "child" }]);
  });

  it("AX-03 shows the child and the saving status in words", async () => {
    const fake = new FakeServices();
    openApp("/", { fake, as: fake.addFamily("FAM-A") });
    await heading("You're ready");
    await screen.findByText("Bee");
    expect(screen.getByText("Saving is on")).toBeDefined();
  });
});

it("F01-A01 the whole sign-up, left and resumed after every step", async () => {
  const fake = new FakeServices();
  const as = fake.addFamily("FAM-E", "consent");
  const resume = () => {
    const app = openApp("/", { fake, as });
    return { ...app, press: (name: string) => app.user.click(app.tab.getByRole("button", { name })) };
  };

  let app = resume();
  for (const box of await app.tab.findAllByRole("checkbox")) {
    await app.user.click(box);
  }
  await app.press("Agree and continue");
  await app.tab.findByRole("heading", { level: 1, name: "Saving your conversations" });

  app = resume();
  await app.user.click(await app.tab.findByRole("radio", { name: /^Save/ }));
  await app.press("Continue");
  await app.tab.findByRole("heading", { level: 1, name: "Your preferences" });

  app = resume();
  await app.tab.findByLabelText(/^Country/);
  await app.press("Save and continue");
  await app.tab.findByRole("heading", { level: 1, name: "Add a child" });

  app = resume();
  const main = within(await app.tab.findByRole("main"));
  await app.user.type(await main.findByLabelText("Nickname"), "Kit");
  await app.user.selectOptions(main.getByLabelText("Birth month"), "2");
  await app.user.selectOptions(
    main.getByLabelText("Birth year"),
    String(new Date().getFullYear() - 6),
  );
  await app.press("Save and continue");
  await app.tab.findByRole("heading", { level: 1, name: "You're ready" });
  await waitFor(() => {
    expect(fake.childrenOf(emailOf("FAM-E")).map(({ alias }) => alias)).toEqual(["Kit"]);
  });
});

describe("a choice can't change while it is being saved (SR-04)", () => {
  it("agreement", async () => {
    const { user, fake } = openAt("consent");
    const boxes = await screen.findAllByRole<HTMLInputElement>("checkbox");
    for (const box of boxes) {
      await user.click(box);
    }
    const answered = fake.hold("POST /api/consent/items");
    await user.click(button("Agree and continue"));
    await screen.findByRole("button", { name: "Saving…" });
    await user.click(boxes[0] as HTMLElement);
    expect(boxes[0]?.checked).toBe(true);
    await user.click(button("I don't agree"));
    expect(screen.queryByText("You can't continue without agreeing")).toBeNull();
    answered();
    await heading("Saving your conversations");
  });

  it("saving on or off", async () => {
    const { user, fake, as } = openAt("storage");
    await user.click(await screen.findByRole("radio", { name: "Save my conversations" }));
    const answered = fake.hold("PUT /api/consent/storage");
    await user.click(button("Continue"));
    await screen.findByRole("button", { name: "Saving…" });
    const off = screen.getByRole<HTMLInputElement>("radio", { name: "Don't save" });
    await user.click(off);
    expect(off.checked).toBe(false);
    answered();
    await heading("Your preferences");
    expect(fake.storageOf(as)).toBe(true);
  });
});

it("F06-S03 turning saving on again says that nothing earlier is carried over", async () => {
  const fake = new FakeServices();
  const { user } = openApp("/", { fake, as: fake.addFamily("FAM-D") });
  await user.click(await screen.findByRole("link", { name: "Turn saving on" }));
  await user.click(await screen.findByRole("radio", { name: "Save my conversations" }));
  await user.click(button("Continue"));
  await heading("You're ready");
  // Marked, because the wording is not reviewed.
  await screen.findByText(
    "[POLICY_COPY: SAVING_ON_AGAIN] From now, conversations are saved. Nothing from the unsaved conversation is carried over.",
  );
});

it("turning saving on for the first time goes on with the next step of signing up", async () => {
  const { user } = openAt("storage");
  await user.click(await screen.findByRole("radio", { name: "Don't save" }));
  await user.click(button("Continue"));
  await user.click(await screen.findByRole("link", { name: "Turn saving on" }));
  await user.click(await screen.findByRole("radio", { name: "Save my conversations" }));
  await user.click(button("Continue"));
  await heading("Your preferences");
});
