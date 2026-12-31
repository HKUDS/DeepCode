import { useEffect, useState } from "react";

import { useMediaQuery } from "../../app/useMediaQuery";
import type { PetInfo } from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";
import { Lanternfish } from "./Lanternfish";
import {
  drawingUrl,
  lookingFrame,
  movement,
  petPicture,
  type PetPicture,
} from "./petLibrary";
import type { FishExtra, PetState } from "./petState";
import styles from "./PetSprite.module.css";

interface SheetProps {
  pet: PetInfo;
  picture: Extract<PetPicture, { kind: "sheet" }>;
  state: PetState;
  heading: "left" | "right" | null;
  angle: number | null;
  still: boolean;
}

function Sheet({ pet, picture, state, heading, angle, still }: SheetProps) {
  const { frames, hold } = movement(pet, picture, state, heading);
  const act = frames.join();
  const pace = state === "asleep" ? 3 : 1;
  const [step, setStep] = useState({ act, index: 0 });
  // Another movement starts from its first frame.
  const index = step.act === act ? step.index : 0;
  useEffect(() => {
    if (still || frames.length < 2) return;
    const timer = setTimeout(() => {
      setStep({ act, index: (index + 1) % frames.length });
    }, hold[index] * pace);
    return () => clearTimeout(timer);
  });
  const looking =
    state === "idle" && angle !== null ? lookingFrame(picture, angle) : null;
  const frame = looking ?? frames[index];
  return (
    <span
      className={styles.sheet}
      style={{ aspectRatio: picture.ratio }}
    >
      <img
        src={picture.url}
        alt=""
        draggable={false}
        style={{
          width: `${picture.columns * 100}%`,
          height: `${picture.rows * 100}%`,
          transform: `translate(${(-(frame % picture.columns) * 100) / picture.columns}%, ${(-Math.floor(frame / picture.columns) * 100) / picture.rows}%)`,
        }}
      />
    </span>
  );
}

export interface PetSpriteProps {
  runtime: ClientRuntime;
  /** A pet of the library, or null for the built-in lanternfish. */
  pet: PetInfo | null;
  color: string;
  extra?: FishExtra;
  state: PetState;
  heading?: "left" | "right" | null;
  /** Where the pointer is from it, in radians; null when it looks nowhere. */
  angle?: number | null;
  onBroken?(): void;
}

/** Any pet, acting out one state. It fills the box it is put in. */
export function PetSprite({
  runtime,
  pet,
  color,
  extra,
  state,
  heading = null,
  angle = null,
  onBroken,
}: PetSpriteProps) {
  const still = useMediaQuery("(prefers-reduced-motion: reduce)");
  const [shown, setShown] = useState<{ pet: PetInfo; picture: PetPicture } | null>(null);
  const key = pet && `${pet.id}@${pet.version}`;
  useEffect(() => {
    if (!pet) return;
    let current = true;
    petPicture(runtime, pet).then(
      (picture) => current && setShown({ pet, picture }),
      () => current && onBroken?.(),
    );
    return () => {
      current = false;
    };
    // The key names the picture; the object is new after every list.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, runtime]);

  if (!pet) return <Lanternfish state={state} color={color} extra={extra} still={still} />;
  if (!shown || `${shown.pet.id}@${shown.pet.version}` !== key) return null;
  const { picture } = shown;
  if (picture.kind === "sheet") {
    return (
      <Sheet
        pet={pet}
        picture={picture}
        state={state}
        heading={heading}
        angle={angle}
        still={still}
      />
    );
  }
  return (
    <span
      className={styles.picture}
      data-state={state}
      data-bubble={(picture.kind === "picture" && picture.opaque) || undefined}
      // A drawing moves by itself; a plain picture is moved.
      data-moves={picture.kind === "drawing" || undefined}
    >
      <img
        src={
          picture.kind === "drawing"
            ? drawingUrl(picture.svg, state, still)
            : picture.url
        }
        alt=""
        draggable={false}
      />
      {picture.kind === "picture" ? (
        <i className={styles.lamp} />
      ) : null}
    </span>
  );
}
