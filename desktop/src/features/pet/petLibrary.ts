import { redrawn } from "../../app/backdropPicture";
import type { PetInfo } from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";
import type { PetState } from "./petState";

/** A pet's picture, told apart by what is in it. */
export type PetPicture =
  | { kind: "sheet"; url: string; columns: number; rows: number; ratio: number }
  /** An SVG with its own movements; `data-state` on its root is the state. */
  | { kind: "drawing"; svg: string }
  /** Any other image. One with a background is shown inside a bubble. */
  | { kind: "picture"; url: string; opaque: boolean };

/** Codex's sheet: 8 columns of 192x208; 9 rows, or 11 with the looking ones. */
const SHEET = { width: 1536, cell: 208, columns: 8, rows: [9, 11] };

interface Movement {
  frames: number[];
  /** How long each frame stays, in milliseconds. */
  hold: number[];
}

function row(index: number, count: number, each: number, last: number): Movement {
  return {
    frames: Array.from({ length: count }, (_, column) => index * SHEET.columns + column),
    hold: Array.from({ length: count }, (_, column) =>
      column === count - 1 ? last : each,
    ),
  };
}

// Rows and timings as Codex's pet contract states them.
const MOVEMENTS: Record<string, Movement> = {
  idle: { frames: [0, 1, 2, 3, 4, 5], hold: [280, 110, 110, 140, 140, 320] },
  "running-right": row(1, 8, 120, 220),
  "running-left": row(2, 8, 120, 220),
  waving: row(3, 4, 140, 280),
  jumping: row(4, 5, 140, 280),
  failed: row(5, 8, 140, 240),
  waiting: row(6, 6, 150, 260),
  running: row(7, 6, 120, 220),
  review: row(8, 6, 150, 280),
};

const ACTS: Record<PetState, string> = {
  idle: "idle",
  working: "running",
  waiting: "waiting",
  done: "review",
  failed: "failed",
  asleep: "idle",
  happy: "waving",
  held: "jumping",
};

export function movement(
  pet: Pick<PetInfo, "animations">,
  picture: { columns: number; rows: number },
  state: PetState,
  /** Which way it is being carried. */
  heading: "left" | "right" | null,
): Movement {
  const names = [heading && `running-${heading}`, ACTS[state], "idle"];
  for (const name of names) {
    if (!name) continue;
    const own = pet.animations[name];
    if (own) {
      return {
        frames: own.frames,
        hold: own.frames.map(() => 1000 / own.fps),
      };
    }
    const standard = MOVEMENTS[name];
    if (
      picture.columns === SHEET.columns &&
      standard.frames.every((frame) => frame < picture.columns * picture.rows)
    ) {
      return standard;
    }
  }
  return { frames: [0], hold: [1000] };
}

/** The frame that looks this way (radians, 0 is right), in sheets that have it. */
export function lookingFrame(
  picture: { columns: number; rows: number },
  angle: number,
): number | null {
  if (picture.columns !== SHEET.columns || picture.rows !== 11) return null;
  // Sixteen ways, clockwise from straight up.
  const way = Math.round((angle / (Math.PI * 2)) * 16 + 4);
  return 9 * SHEET.columns + (((way % 16) + 16) % 16);
}

function decoded(url: string): Promise<HTMLImageElement> {
  const image = new Image();
  image.src = url;
  return image.decode().then(() => image);
}

/** Whether every corner is painted: a photo, not a cut-out figure. */
function isOpaque(image: HTMLImageElement): boolean {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 32;
  const context = canvas.getContext("2d", { willReadFrequently: true });
  if (!context) return false;
  context.drawImage(image, 0, 0, 32, 32);
  return [
    [1, 1],
    [30, 1],
    [1, 30],
    [30, 30],
  ].every(([x, y]) => context.getImageData(x, y, 1, 1).data[3] > 240);
}

async function load(runtime: ClientRuntime, pet: PetInfo): Promise<PetPicture> {
  let data = "";
  let mediaType: string | null = null;
  for (let offset: number | null = 0; offset !== null; ) {
    const part: { data: string; mediaType: string | null; next: number | null } =
      await runtime.request("pets/read", { petId: pet.id, offset });
    data += part.data;
    mediaType = part.mediaType;
    offset = part.next;
  }
  if (mediaType === "image/svg+xml") {
    const bytes = Uint8Array.from(atob(data), (byte) => byte.charCodeAt(0));
    return { kind: "drawing", svg: new TextDecoder().decode(bytes) };
  }
  const url = `data:${mediaType};base64,${data}`;
  const image = await decoded(url);
  const { naturalWidth: width, naturalHeight: height } = image;
  const rows = height / SHEET.cell;
  const grid =
    pet.frame ??
    (width === SHEET.width && SHEET.rows.includes(rows)
      ? { columns: SHEET.columns, rows }
      : null);
  if (grid) {
    const ratio = width / grid.columns / (height / grid.rows);
    return { kind: "sheet", url, ...grid, ratio };
  }
  return { kind: "picture", url, opaque: isOpaque(image) };
}

// Read once per version of the picture, however many places show it.
const loaded = new Map<string, Promise<PetPicture>>();

export function petPicture(
  runtime: ClientRuntime,
  pet: PetInfo,
): Promise<PetPicture> {
  const key = `${pet.id}@${pet.version}`;
  let picture = loaded.get(key);
  if (!picture) {
    picture = load(runtime, pet);
    loaded.set(key, picture);
    picture.catch(() => loaded.delete(key));
  }
  return picture;
}

/** A drawing acting out one state, as an image: its scripts and links are dead. */
export function drawingUrl(svg: string, state: PetState, still: boolean): string {
  const drawing = new DOMParser().parseFromString(svg, "image/svg+xml");
  const root = drawing.documentElement;
  root.setAttribute("data-state", state);
  if (still) {
    const stop = drawing.createElementNS("http://www.w3.org/2000/svg", "style");
    stop.textContent = "*{animation:none!important;transition:none!important}";
    root.append(stop);
  }
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(
    new XMLSerializer().serializeToString(drawing),
  )}`;
}

const UPLOAD_PART = 480 * 1024;

/** Photos are far larger than a pet is ever shown; a sheet stays as it is. */
async function shrunk(file: Blob): Promise<Blob> {
  const { width, height } = await createImageBitmap(file);
  const isSheet =
    width === SHEET.width && SHEET.rows.includes(height / SHEET.cell);
  return isSheet && /png|webp/.test(file.type)
    ? file
    : redrawn(file, 512, "image/png");
}

/** Keep a picture, an SVG drawing or a zipped pet someone made. */
export async function addPet(
  runtime: ClientRuntime,
  file: File,
): Promise<PetInfo> {
  const whole = /\.(zip|svg)$/i.test(file.name);
  const picture = whole ? file : await shrunk(file);
  const bytes = new Uint8Array(await picture.arrayBuffer());
  let uploadId: string | undefined;
  for (let start = 0; start < bytes.length; start += UPLOAD_PART) {
    let binary = "";
    for (const byte of bytes.subarray(start, start + UPLOAD_PART)) {
      binary += String.fromCharCode(byte);
    }
    const sent = await runtime.request("pets/upload", {
      data: btoa(binary),
      ...(uploadId ? { uploadId } : {}),
    });
    uploadId = sent.uploadId;
  }
  // A pack brings its own name; a bare picture is called what its file is.
  const name = /\.zip$/i.test(file.name) ? "" : file.name.replace(/\.[^.]+$/, "");
  return (await runtime.request("pets/save", { name, uploadId })).pet;
}
