import { describe, expect, it } from "vitest";
import { linkedFile, readableCommand } from "./sessionFolder";

const folder = "/Users/me/Test_workbench";

describe("readableCommand", () => {
  it("leaves out a cd into the Session's folder", () => {
    expect(readableCommand(`cd ${folder} && npm test`, folder)).toBe("npm test");
    expect(readableCommand(`cd ${folder}/ && git status`, folder)).toBe("git status");
    expect(readableCommand(`cd "${folder}"; ls -la`, folder)).toBe("ls -la");
    expect(readableCommand(`  cd '${folder}'  &&  python3 - <<'EOF'`, folder)).toBe(
      "python3 - <<'EOF'",
    );
  });

  it("keeps a cd into another folder, which says where the command ran", () => {
    expect(readableCommand(`cd ${folder}/web && npm test`, folder)).toBe(
      `cd ${folder}/web && npm test`,
    );
    expect(readableCommand("cd /tmp && ls", folder)).toBe("cd /tmp && ls");
  });

  it("keeps anything else as it is", () => {
    expect(readableCommand("npm test", folder)).toBe("npm test");
    expect(readableCommand(`cd ${folder}`, folder)).toBe(`cd ${folder}`);
    expect(readableCommand(`cd ${folder} && `, folder)).toBe(`cd ${folder} && `);
    expect(readableCommand(`cd ${folder} || exit 1`, folder)).toBe(
      `cd ${folder} || exit 1`,
    );
    expect(readableCommand(`cd ${folder} && npm test`, null)).toBe(
      `cd ${folder} && npm test`,
    );
  });

  it("handles Windows folders", () => {
    const windows = "C:\\Users\\me\\proj";
    expect(readableCommand(`cd "${windows}" && dir`, windows)).toBe("dir");
    expect(readableCommand(`cd ${windows}\\ && dir`, windows)).toBe("dir");
  });
});

describe("linkedFile", () => {
  it.each([
    ["src/app.py", "src/app.py"],
    ["./src/app.py:3", "src/app.py"],
    ["src/app.py:3:5", "src/app.py"],
    ["src/app.py#L3-L9", "src/app.py"],
    [`${folder}/src/my%20app.py`, "src/my app.py"],
    [`file://${folder}/README.md`, "README.md"],
    ["src/../README.md", "README.md"],
  ])("finds %s in the Session's folder", (href, path) => {
    expect(linkedFile(href, folder)).toBe(path);
  });

  it.each(["/etc/hosts", "../secret", "src/../../secret", `${folder}-old/a.py`, "vscode://file/a.py", "%zz", folder + "/"])(
    "finds no file of the folder in %s",
    (href) => {
      expect(linkedFile(href, folder)).toBeNull();
    },
  );

  it("handles Windows folders", () => {
    expect(linkedFile("file:///C:/proj/src/a.py", "C:\\proj")).toBe("src/a.py");
    expect(linkedFile("C:\\proj\\src\\a.py:4", "C:\\proj")).toBe("src/a.py");
    expect(linkedFile("D:\\other\\a.py", "C:\\proj")).toBeNull();
  });
});
