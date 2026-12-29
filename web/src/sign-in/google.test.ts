import { beforeEach, describe, expect, it } from "vitest";
import { readGoogleReturn } from "./google";

const RETURN_TO = "parvarish-return-to";

function comeBack(address: string, returnTo = "/children") {
  window.history.replaceState(null, "", address);
  sessionStorage.setItem(RETURN_TO, returnTo);
  return readGoogleReturn();
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
});

describe("coming back from Google", () => {
  it("takes the one-time code out of the address at once, and forgets the page name", () => {
    expect(comeBack("/sign-in/google?code=one-time")).toEqual({
      result: "code",
      code: "one-time",
      returnTo: "/children",
      inWindow: false,
    });
    expect(window.location.href).toBe("http://localhost:3000/sign-in/google");
    expect(sessionStorage).toHaveLength(0);
  });

  it.each([
    ["cancelled", "?error=access_denied&error_description=Raw"],
    ["cancelled", "#error=access_denied&error_description=Raw"],
    // Supabase itself refusing a new account also says access_denied, with a code.
    ["failed", "?error=access_denied&error_code=signup_disabled&error_description=Raw"],
    ["failed", "?error=server_error&error_code=unexpected_failure"],
    ["failed", ""],
  ])("reads %s from %s, and keeps none of its text", (result, end) => {
    expect(comeBack(`/sign-in/google${end}`)).toMatchObject({ result });
    expect(window.location.href).toBe("http://localhost:3000/sign-in/google");
  });

  it.each(["https://outside.invalid/", "//outside.invalid", "/children/../x", "javascript:1"])(
    "ignores %s as the page to return to",
    (address) => {
      expect(comeBack("/sign-in/google?code=x", address)).toMatchObject({ returnTo: "/home" });
    },
  );

  it("is nothing on any other page", () => {
    expect(comeBack("/sign-in?code=x")).toBeNull();
  });
});
