import type { Mood } from "../../app/attention";
import { storedState } from "../../app/storedState";
import type { Project } from "../../generated/app-server";

/** What a companion can act out. Every kind of pet answers to these words. */
export type PetState =
  | "idle"
  | "working"
  | "waiting"
  | "done"
  | "failed"
  | "asleep"
  | "happy"
  | "held";

export const PET_STATES: readonly PetState[] = [
  "idle",
  "working",
  "waiting",
  "done",
  "failed",
  "asleep",
  "happy",
  "held",
];

/** A queued Session is standing still, whatever it is called. */
export const petState = (mood: Mood): PetState =>
  mood === "queued" ? "idle" : mood;

export const LANTERNFISH = "lanternfish";
/** Body colours that stay apart from each other on light and dark water. */
export const FISH_COLORS = [
  "#0a93d2",
  "#12a594",
  "#7c66dc",
  "#e2654a",
  "#d99a00",
  "#d6589f",
  "#46a758",
  "#7b8794",
] as const;
export const FISH_EXTRAS = ["none", "mask", "headphones", "cap", "bow"] as const;
export type FishExtra = (typeof FISH_EXTRAS)[number];

export const PET_SIZES = { min: 48, max: 150, step: 2 } as const;

export interface PetPreferences {
  /** "" for none, the built-in fish, or the id of a pet in the library. */
  pet: string;
  /** The built-in fish's own name; other pets bring theirs. */
  name: string;
  color: string;
  extra: FishExtra;
  size: number;
  /** Where it was put, as a share of the free space; null: its usual place. */
  place: { x: number; y: number } | null;
}

const share = (value: unknown) =>
  typeof value === "number" && value >= 0 && value <= 1 ? value : null;

function sanitize(value: unknown): PetPreferences {
  const raw = (value ?? {}) as Record<string, unknown>;
  const place = (raw.place ?? {}) as Record<string, unknown>;
  const [x, y] = [share(place.x), share(place.y)];
  const size = typeof raw.size === "number" ? raw.size : 92;
  return {
    pet: typeof raw.pet === "string" ? raw.pet : LANTERNFISH,
    name: typeof raw.name === "string" ? raw.name.slice(0, 40) : "",
    color: FISH_COLORS.find((color) => color === raw.color) ?? FISH_COLORS[0],
    extra: FISH_EXTRAS.find((extra) => extra === raw.extra) ?? "none",
    size: Math.min(PET_SIZES.max, Math.max(PET_SIZES.min, Math.round(size))),
    place: x === null || y === null ? null : { x, y },
  };
}

export const petPreferences = storedState("deepcode.desktop.pet.v1", sanitize);

export function changePet(patch: Partial<PetPreferences>): void {
  petPreferences.change((current) => sanitize({ ...current, ...patch }));
}

/** When the user's own pets were last changed, for all that show one. */
export const petsChanged = storedState(
  "deepcode.desktop.petsChanged.v1",
  (value) => Number(value) || 0,
);

export function noteChangedPets(): void {
  petsChanged.set(Date.now());
}

/** Each Project's colour, by age, so that no two of the first six share one
 * and a new Project changes nobody's. The blue is the companion's own. */
export function projectColors(
  projects: readonly Project[],
): ReadonlyMap<string, string> {
  const hues = FISH_COLORS.slice(1, -1);
  return new Map(
    [...projects]
      .sort((left, right) => left.createdAt.localeCompare(right.createdAt))
      .map((project, index) => [project.id, hues[index % hues.length]]),
  );
}
