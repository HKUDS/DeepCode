/**
 * Row identity and capacity fields.
 *
 * The editor used the array index as the React key with uncontrolled
 * capacity inputs, so removing a row left the previous row's DOM in place
 * showing a capacity that belonged to the deleted model — and saving wrote
 * it onto the surviving one.
 */

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, test, vi } from "vitest";

import { initI18n } from "../../app/i18n";
import { ModelListEditor } from "./ModelListEditor";
import type { ManualModelEntry } from "../../generated/app-server";

initI18n();
afterEach(cleanup);

function Harness() {
  const [entries, setEntries] = useState<ManualModelEntry[]>([
    { id: "alpha", contextWindow: 111000 },
    { id: "beta", contextWindow: 222000 },
  ]);
  return <ModelListEditor entries={entries} onChange={setEntries} />;
}

const caps = () =>
  (screen.getAllByPlaceholderText("Inherit · e.g. 128K or 1M") as HTMLInputElement[]).map(
    (i) => i.value,
  );
const ids = () =>
  (screen.getAllByPlaceholderText("provider/model-id") as HTMLInputElement[]).map(
    (i) => i.value,
  );

test("a removed row takes its capacities with it", () => {
  render(<Harness />);
  screen.getAllByText("Capacities").forEach((s) => fireEvent.click(s));
  expect(caps()).toEqual(["111K", "", "222K", ""]);
  fireEvent.click(screen.getByRole("button", { name: /Remove model alpha/ }));
  expect(ids()).toEqual(["beta"]);
  expect(caps()).toEqual(["222K", ""]);
});

test("editing an id keeps the row's own capacity", () => {
  render(<Harness />);
  screen.getAllByText("Capacities").forEach((s) => fireEvent.click(s));
  const idInputs = screen.getAllByPlaceholderText(
    "provider/model-id",
  ) as HTMLInputElement[];
  fireEvent.change(idInputs[0], { target: { value: "alpha-2" } });
  expect(ids()).toEqual(["alpha-2", "beta"]);
  expect(caps()).toEqual(["111K", "", "222K", ""]);
});

test("a capacity with a thousands comma is the whole number, not its start", () => {
  const change = vi.fn();
  function Recorder() {
    const [entries, setEntries] = useState<ManualModelEntry[]>([{ id: "alpha" }]);
    change(entries[0].contextWindow);
    return <ModelListEditor entries={entries} onChange={setEntries} />;
  }
  render(<Recorder />);
  const field = screen.getByLabelText("Context window") as HTMLInputElement;
  for (const typed of ["200", "200,", "200,000"]) {
    fireEvent.change(field, { target: { value: typed } });
    expect(field.value).toBe(typed);
  }
  expect(change).toHaveBeenLastCalledWith(200_000);
  fireEvent.blur(field);
  expect(field.value).toBe("200K");
});

test("text that is no number stays, marked, after leaving the field", () => {
  render(<Harness />);
  const [field] = screen.getAllByLabelText(/Context window/) as HTMLInputElement[];
  fireEvent.change(field, { target: { value: "1e6" } });
  fireEvent.blur(field);
  expect(field.value).toBe("1e6");
  expect(field.getAttribute("aria-invalid")).toBe("true");
  // The text belongs to the removed row, not to the one that moves up.
  fireEvent.click(screen.getByRole("button", { name: /Remove model alpha/ }));
  expect(caps()).toEqual(["222K", ""]);
});

test("unparseable capacity text stays visible without corrupting the value", () => {
  render(<Harness />);
  screen.getAllByText("Capacities").forEach((s) => fireEvent.click(s));
  const first = (screen.getAllByPlaceholderText("Inherit · e.g. 128K or 1M") as HTMLInputElement[])[0];
  fireEvent.change(first, { target: { value: "12KB" } });
  expect(first.value).toBe("12KB");
  fireEvent.change(first, { target: { value: "128K" } });
  expect(first.value).toBe("128K");
});
