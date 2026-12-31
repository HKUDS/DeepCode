import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { MarkdownContent } from "./MarkdownContent";
import { OpenFileContext, SessionFolderContext } from "./sessionFolder";

describe("MarkdownContent", () => {
  afterEach(cleanup);

  it("renders GFM, safe external links, and highlighted code blocks", () => {
    const view = render(
      <MarkdownContent>
        {[
          "## Result",
          "",
          "- [x] verified",
          "",
          "| file | status |",
          "| --- | --- |",
          "| `App.tsx` | changed |",
          "",
          "[documentation](https://example.com/docs)",
          "",
          "```ts",
          "const ready = true;",
          "```",
        ].join("\n")}
      </MarkdownContent>,
    );

    expect(screen.getByRole("heading", { name: "Result" })).toBeTruthy();
    expect(screen.getByRole("table")).toBeTruthy();
    expect(screen.getByRole("checkbox")).toBeTruthy();
    const link = screen.getByRole("link", { name: "documentation" });
    expect(link.getAttribute("href")).toBe("https://example.com/docs");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(view.container.querySelector("pre")?.textContent).toContain(
      "const ready = true;",
    );
    expect(screen.getByRole("button", { name: "Copy code" })).toBeTruthy();
    expect(view.container.querySelector("script")).toBeNull();
  });

  it("keeps its links and code blocks while more text arrives", async () => {
    const written = "[app](app.py) and [docs](https://example.com)\n\n```ts\nready();\n```\n";
    const page = (text: string) => (
      <SessionFolderContext.Provider value="/project">
        <OpenFileContext.Provider value={() => {}}>
          <MarkdownContent>{text}</MarkdownContent>
        </OpenFileContext.Provider>
      </SessionFolderContext.Provider>
    );
    const view = render(page(written));
    const parts = () => [
      screen.getByRole("button", { name: "app" }),
      screen.getByRole("link", { name: "docs" }),
      screen.getByRole("button", { name: "Copy code" }),
    ];
    const before = parts();
    view.rerender(page(`${written}\nMore`));
    parts().forEach((part, index) => expect(part).toBe(before[index]));

    // jsdom has no clipboard, as a page without https has none.
    fireEvent.click(before[2]);
    expect(await screen.findByRole("button", { name: "Couldn't copy" })).toBe(before[2]);
  });

  it("shows raw HTML from an Agent response as text, never as elements", () => {
    const view = render(
      <MarkdownContent>
        {'Safe text\n\n<script>window.location = "https://example.com"</script>'}
      </MarkdownContent>,
    );

    expect(screen.getByText("Safe text")).toBeTruthy();
    expect(view.container.querySelector("script")).toBeNull();
    expect(view.container.textContent).toContain(
      '<script>window.location = "https://example.com"</script>',
    );
  });

  it("opens a linked file of the project, and shows any other path as code", () => {
    const openFile = vi.fn();
    const view = render(
      <SessionFolderContext value="/work/shop">
        <OpenFileContext value={openFile}>
          <MarkdownContent>
            {"[cart](/work/shop/src/cart.ts:12) [hosts](/etc/hosts) [up](../secret.txt) [top](#top) [x](javascript:alert(1))"}
          </MarkdownContent>
        </OpenFileContext>
      </SessionFolderContext>,
    );

    fireEvent.click(screen.getByRole("button", { name: "cart" }));
    expect(openFile).toHaveBeenCalledWith("src/cart.ts");
    expect(screen.getByText("hosts").tagName).toBe("CODE");
    expect(screen.getByText("up").tagName).toBe("CODE");
    expect(view.container.querySelector("a")).toBeNull();
  });
});
