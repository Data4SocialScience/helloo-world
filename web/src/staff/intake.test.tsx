import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { reviewer, uuid } from "../../browser-tests/staff/examples";
import { Intake, parseFile } from "./intake";
import { Failure } from "./api";
import type { Schema } from "./policy";

const source = { card_id: "example", version: 2, fingerprint: "b".repeat(64) };
const file = {
  selection: [source],
  workbook_rows: "exact\r\n  text",
  dependencies: {
    cards: [],
    situations: [],
    sources: [],
    captures: [],
    codebook: [],
    rights_register: { external_id: "fixture" },
    inventory: [],
    bindings: [],
  },
};
const report = {
  fingerprint: "a".repeat(64),
  ready: [source],
  held: [],
  blocked: [],
  omitted: [],
  unchanged: [],
  issues: [],
};
const bytes = new TextEncoder().encode(JSON.stringify(file));
function choose() {
  fireEvent.change(screen.getByLabelText(/Prepared draft file/), {
    target: { files: [{ size: bytes.length, arrayBuffer: () => Promise.resolve(bytes.buffer) }] },
  });
}
it("F07-AC17 planned imports retain exact workbook text and reject missing inventory", () => {
  expect(parseFile(JSON.stringify(file)).workbook_rows).toBe(file.workbook_rows);
  expect(() => parseFile(JSON.stringify({ ...file, dependencies: {} }))).toThrow();
});
for (const changed of [true, false]) {
  it(
    "F07-AC22 AC23 missing receipt requires explicit identical recheck, changed=" + String(changed),
    async () => {
      const check = vi
        .fn()
        .mockResolvedValueOnce(report)
        .mockResolvedValueOnce({ ...report, fingerprint: changed ? "c".repeat(64) : report.fingerprint });
      const commit = vi
        .fn()
        .mockRejectedValueOnce(new Failure(503))
        .mockImplementationOnce((body: Schema["FileCommit"]) =>
          Promise.resolve({
            author_id: reviewer.staff_id,
            receipt_id: body.receipt_id,
            fingerprint: body.checked_fingerprint,
            committed_at: new Date().toISOString(),
            items: [
              { source, version_id: uuid(1), card_id: uuid(2), outcome: "created", held_at_import: false },
            ],
          }),
        );
      const lookup = vi.fn().mockRejectedValue(new Failure(404));
      render(<Intake staff={reviewer} fake={{ check, commit, lookup }} open={vi.fn()} />);
      choose();
      fireEvent.click(await screen.findByText("Check entire file"));
      fireEvent.click(await screen.findByText(/Confirm draft import/));
      fireEvent.click(await screen.findByText("Look up receipt"));
      fireEvent.click(await screen.findByText("Check entire file"));
      expect(commit).toHaveBeenCalledTimes(1);
      if (changed) {
        await screen.findByText(/File or checks changed/);
        expect(screen.queryByText(/Replay identical/)).toBeNull();
      } else {
        fireEvent.click(await screen.findByText(/Replay identical/));
        await screen.findByText(/Receipt confirmed/);
        expect(commit.mock.calls[1]).toEqual(commit.mock.calls[0]);
      }
    },
  );
}
