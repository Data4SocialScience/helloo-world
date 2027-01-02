import { Button, TextField } from "../ui/controls";
import { Catalog } from "./catalog";
import type { Api } from "./api";
import type { Schema } from "./policy";

type Fields = Schema["ReviewFields"];
type Option = Schema["FixedOption"];
export function invalidAsset(f: Fields) {
  const errors: string[] = [];
  if (!f.key || Object.values(f).some((v) => typeof v === "string" && !v.trim()))
    errors.push("Complete the empty fields.");
  if (f.fact || f.options) {
    const options = f.options ?? [];
    if (!f.fact || options.length < 2 || options.filter((o) => o.value === "unknown").length !== 1)
      errors.push("Include a fact, one unknown answer and at least one other answer.");
    if (
      new Set(options.map((o) => o.code.trim())).size !== options.length ||
      new Set(options.map((o) => o.label.trim().toLowerCase())).size !== options.length ||
      options.some(
        (o) =>
          !o.code.trim() ||
          !o.label.trim() ||
          o.code === "declined" ||
          o.value === "declined" ||
          (o.value !== "unknown" &&
            (f.fact?.value_type === "number"
              ? !Number.isFinite(o.value)
              : f.fact?.value_type === "boolean"
                ? typeof o.value !== "boolean"
                : typeof o.value !== "string" || !o.value.trim())),
      )
    )
      errors.push("Use distinct codes and labels with a value of the chosen fact type.");
  }
  return errors;
}
export function AssetFields({
  fields: f,
  kind,
  change,
  api,
}: {
  fields: Fields;
  kind: Schema["ReviewKind"];
  change: (f: Fields) => void;
  api: Api;
}) {
  const options = f.options ?? [];
  function option(i: number, data: Partial<Option>) {
    change({ ...f, options: options.map((o, n) => (n === i ? { ...o, ...data } : o)) });
  }
  function field(key: "wording" | "country" | "service" | "verified_date" | "behaviour" | "criteria") {
    return (
      <TextField
        label={key.replaceAll("_", " ")}
        type={key === "verified_date" ? "date" : "text"}
        value={f[key] ?? ""}
        onChange={(e) => {
          change({ ...f, [key]: e.target.value });
        }}
      />
    );
  }
  return (
    <article>
      <h2>
        {f.key} · {kind.replaceAll("_", " ")}
      </h2>
      <p>Category · {f.category.replaceAll("_", " ")}</p>
      {kind === "goal_template" ? (
        <>
          {field("behaviour")}
          {field("criteria")}
        </>
      ) : (
        field("wording")
      )}
      {kind === "referral_contact" && (
        <>
          {field("country")}
          {field("service")}
          {field("verified_date")}
        </>
      )}
      {kind === "question" && (
        <>
          <Catalog<Schema["FactDefinition"]>
            api={api}
            kind="fact"
            label="Registered fact"
            describe={(entry) => entry.key + " · " + entry.value_type}
            select={(fact) => {
              change({ ...f, fact, options });
            }}
          />
          <p>
            {f.fact?.definition} · {f.fact?.value_type}
          </p>
          <p>Keep options in reading order. Give exactly one the value unknown.</p>
          {options.map((o, i) => (
            <fieldset key={i}>
              <legend>Answer {i + 1}</legend>
              <TextField
                label="Code"
                value={o.code}
                onChange={(e) => {
                  option(i, { code: e.target.value });
                }}
              />
              <TextField
                label="Label"
                value={o.label}
                onChange={(e) => {
                  option(i, { label: e.target.value });
                }}
              />
              <label>
                <input
                  type="checkbox"
                  checked={o.value === "unknown"}
                  onChange={(e) => {
                    option(i, { value: e.target.checked ? "unknown" : "" });
                  }}
                />{" "}
                Unknown answer
              </label>
              {o.value !== "unknown" &&
                (f.fact?.value_type === "boolean" ? (
                  <label>
                    Value
                    <select
                      value={String(o.value)}
                      onChange={(e) => {
                        option(i, { value: e.target.value === "" ? "" : e.target.value === "true" });
                      }}
                    >
                      <option value="">Choose</option>
                      <option>true</option>
                      <option>false</option>
                    </select>
                  </label>
                ) : (
                  <TextField
                    label="Value"
                    value={String(o.value)}
                    onChange={(e) => {
                      const v = e.target.value;
                      option(i, {
                        value:
                          f.fact?.value_type === "number" && v.trim() && String(Number(v)) === v
                            ? Number(v)
                            : v,
                      });
                    }}
                  />
                ))}
              <Button
                kind="quiet"
                onClick={() => {
                  change({ ...f, options: options.filter((_, n) => n !== i) });
                }}
              >
                Remove answer {i + 1}
              </Button>
            </fieldset>
          ))}
          <Button
            onClick={() => {
              change({ ...f, options: [...options, { code: "", label: "", value: "" }] });
            }}
          >
            Add answer
          </Button>
        </>
      )}
    </article>
  );
}
