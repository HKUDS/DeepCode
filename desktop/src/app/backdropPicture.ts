import { storedState } from "./storedState";
import { useAppearance } from "./useAppearance";

/** The user's own picture behind the conversation, as a data URL. It stays in
 * this browser, apart from the other preferences because of its size. */
export const backdropPicture = storedState(
  "deepcode.desktop.backdrop.v1",
  (value) =>
    typeof value === "string" && value.startsWith("data:image/") ? value : "",
);

/** The backdrop that can be shown now, if one is chosen. */
export function useBackdrop(): "sea" | "picture" | null {
  const { backdrop } = useAppearance().appearance;
  const picture = backdropPicture.use();
  return backdrop === "none" || (backdrop === "picture" && !picture)
    ? null
    : backdrop;
}

/** The picture at a size a page needs, drawn anew: what else the file holds,
 * such as where it was taken, is left behind. */
export async function redrawn(
  file: Blob,
  longest: number,
  type: "image/png" | "image/jpeg",
): Promise<Blob> {
  const image = await createImageBitmap(file);
  const scale = Math.min(1, longest / Math.max(image.width, image.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(image.width * scale));
  canvas.height = Math.max(1, Math.round(image.height * scale));
  canvas.getContext("2d")?.drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) =>
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error("No picture"))),
      type,
      0.82,
    ),
  );
}

export async function setBackdropPicture(file: Blob): Promise<void> {
  const picture = await redrawn(file, 1920, "image/jpeg");
  const url = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("No picture"));
    reader.readAsDataURL(picture);
  });
  backdropPicture.set(url);
}
