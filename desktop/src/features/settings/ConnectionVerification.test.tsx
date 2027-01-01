import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import type { ProviderTestResult } from "../../generated/app-server";
import { ConnectionVerification } from "./ConnectionVerification";

afterEach(cleanup);

it("says in a provider's row why it failed, and nothing when it did not", () => {
  const passed = { id: "credential", status: "passed", detail: "Key found" };
  const refused = { id: "catalog", status: "failed", detail: "Connection refused" };
  const result = (status: string, stages: object[]) =>
    ({ status, latencyMs: 4, stages }) as unknown as ProviderTestResult;
  const { container, rerender } = render(
    <ConnectionVerification result={result("error", [passed, refused])} compact />,
  );
  expect(screen.getByText("Model catalog: Connection refused")).toBeTruthy();

  rerender(<ConnectionVerification result={result("connected", [passed])} compact />);
  expect(container.textContent).toBe("");
});
