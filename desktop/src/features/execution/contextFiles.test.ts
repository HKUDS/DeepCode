import { expect, it } from "vitest";

import { fileName, isPicture, isUpload, pastedFile, splitContextFiles, withContextFiles } from "./contextFiles";

it("takes the attached files back out of the prompt that carries them", () => {
  const upload = "deepcode-upload-58de398276c05e1f58de3982-月报.png";
  const text = withContextFiles("看看这两个", [`/work/${upload}`, "/work/src/a.py"], "/work");
  expect(splitContextFiles(text)).toEqual({
    prompt: "看看这两个",
    paths: [upload, "src/a.py"],
  });
  expect(fileName(upload)).toBe("月报.png");
  expect(splitContextFiles("no files here")).toEqual({ prompt: "no files here", paths: [] });
});

it("tells an uploaded copy from a file of the project", () => {
  const upload = "/work/.deepcode/uploads/deepcode-upload-58de398276c05e1f58de3982-a.png";
  expect(isUpload(upload)).toBe(true);
  expect(fileName(upload)).toBe("a.png");
  expect(isUpload("/work/src/a.py")).toBe(false);
});

it("knows a picture by its name; a drawing in SVG is text", () => {
  expect(["/work/a.PNG", "b.jpeg", "photo.heic"].every(isPicture)).toBe(true);
  expect(["a.svg", "png", "/work/a.png.md"].some(isPicture)).toBe(false);
});

it("names a picture from the clipboard after the time", () => {
  const at = new Date(2026, 6, 4, 9, 5, 7);
  const name = (file: string) => pastedFile(new File(["x"], file), at).name;
  expect(name("image.png")).toBe("pasted-image-2026-07-04-090507.png");
  expect(name("月报.png")).toBe("月报.png");
});
