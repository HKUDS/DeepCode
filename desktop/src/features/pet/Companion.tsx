import { EyeOff, Palette, Undo2 } from "lucide-react";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import { useTranslation } from "react-i18next";

import { MOODS, type Mood } from "../../app/attention";
import { sessionTitle } from "../../app/sessionTitle";
import { useMediaQuery } from "../../app/useMediaQuery";
import { usePendingApprovals } from "../../app/usePendingApprovals";
import { Dialog } from "../../components/Dialog";
import type { Project, Thread } from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";
import { Lanternfish } from "./Lanternfish";
import { MOOD_LABELS } from "./moodLabels";
import { PetSprite } from "./PetSprite";
import { changePet, petState, projectColors, type PetState } from "./petState";
import { SessionNote } from "./SessionNote";
import { useChosenPet } from "./usePets";
import styles from "./Companion.module.css";

const SLEEPS_AFTER = 3 * 60_000;
const SAYS_FOR = 9_000;
/** A press that travels less is a click, however long it is held. */
const DRAG_FROM = 5;
const EDGE = 10;
/** Above it there is room for what it says. */
const SAYS_ABOVE = 96;

interface Point {
  x: number;
  y: number;
}

interface CompanionProps {
  runtime: ClientRuntime;
  connected: boolean;
  projects: Project[];
  threads: Thread[];
  moods: ReadonlyMap<string, Mood>;
  /** The Sessions on screen: what happens there needs no telling. */
  viewed: ReadonlyArray<string | null>;
  /** Changes whenever the page around it is laid out anew. */
  page: string;
  /** On pages full of controls it keeps out of the way. */
  small?: boolean;
  onOpenThread(threadId: string): void;
  onCustomize(): void;
}

/** The message box with what stands on it, like the Goal bar. */
const messageArea = (area: HTMLElement) =>
  area.querySelector("[data-composer]")?.closest("footer");

/** Its usual place: beside the message box where there is room, else on top of
 * its right end, so it never lies over anything to press. */
function usualPlace(area: HTMLElement, size: number): Point & { perched?: boolean } {
  const bounds = area.getBoundingClientRect();
  const box = area.querySelector("[data-composer]")?.getBoundingClientRect();
  const top = messageArea(area)?.firstElementChild?.getBoundingClientRect().top;
  const corner = {
    x: bounds.width - size - 14,
    y: bounds.height - size - 14,
  };
  if (!box || top === undefined) return corner;
  const beside = bounds.right - box.right >= size + 16;
  // An empty page has room below the box, too, but nothing to sit by there.
  // On a narrow one that is still its place: on the box it would cover the
  // greeting, which reaches as far as the box does.
  const fresh = bounds.bottom - box.bottom > size + 40;
  if (beside !== fresh) return corner;
  return {
    x: Math.min(box.right - bounds.left - size - 12, corner.x),
    y: top - bounds.top - size * 0.93,
    perched: true,
  };
}

export function Companion(props: CompanionProps) {
  const { preferences, pet } = useChosenPet(props.runtime, props.connected);
  if (!preferences.pet) return null;
  return <Swimmer {...props} preferences={preferences} pet={pet} />;
}

function Swimmer({
  runtime,
  projects,
  threads,
  moods,
  viewed,
  page,
  small,
  onOpenThread,
  onCustomize,
  preferences,
  pet,
}: CompanionProps & ReturnType<typeof useChosenPet>) {
  const { t } = useTranslation();
  const still = useMediaQuery("(prefers-reduced-motion: reduce)");
  const { place } = preferences;
  const size = small ? Math.min(preferences.size, 52) : preferences.size;
  const rootRef = useRef<HTMLDivElement | null>(null);
  const position = useRef<Point>({ x: 0, y: 0 });
  const [open, setOpen] = useState(false);
  const [heading, setHeading] = useState<"left" | "right" | null>(null);
  const [held, setHeld] = useState(false);
  const [gliding, setGliding] = useState(false);
  const [stroked, setStroked] = useState(false);
  const [asleep, setAsleep] = useState(false);
  const [angle, setAngle] = useState<number | null>(null);
  const [side, setSide] = useState({ up: true, above: true, left: true });

  const news = threads
    .filter((thread) => moods.get(thread.id) !== "idle")
    .sort(
      (left, right) =>
        MOODS.indexOf(moods.get(left.id) ?? "idle") -
          MOODS.indexOf(moods.get(right.id) ?? "idle") ||
        right.updatedAt.localeCompare(left.updatedAt),
    );
  const mood = (news[0] && moods.get(news[0].id)) ?? "idle";
  const waiting = news.filter((thread) => moods.get(thread.id) === "waiting");
  const colors = projectColors(projects);
  const working = news.filter((thread) => moods.get(thread.id) === "working");
  const { approvals, busy, respond } = usePendingApprovals(
    runtime,
    waiting.map((thread) => thread.id),
    open,
  );

  const move = useCallback((point: Point) => {
    const root = rootRef.current;
    const area = root?.parentElement;
    if (!root || !area) return;
    const within = {
      x: Math.min(Math.max(point.x, EDGE), area.clientWidth - root.offsetWidth - EDGE),
      y: Math.min(Math.max(point.y, EDGE), area.clientHeight - root.offsetHeight - EDGE),
    };
    position.current = within;
    root.style.transform = `translate(${within.x}px, ${within.y}px)`;
    setSide({
      up: within.y > area.clientHeight / 2,
      above: within.y > SAYS_ABOVE,
      left: within.x + root.offsetWidth / 2 > area.clientWidth / 2,
    });
  }, []);

  // Where it belongs, now and whenever the page around it changes shape.
  const settle = useCallback(() => {
    const root = rootRef.current;
    const area = root?.parentElement;
    if (!root || !area) return;
    const chosen = preferences.place;
    const usual = usualPlace(area, root.offsetWidth);
    // The conversation's last lines end above it.
    area.style.setProperty(
      "--perch",
      !chosen && usual.perched ? `${root.offsetWidth}px` : "0px",
    );
    move(
      chosen
        ? {
            x: chosen.x * (area.clientWidth - root.offsetWidth),
            y: chosen.y * (area.clientHeight - root.offsetHeight),
          }
        : usual,
    );
  }, [move, preferences]);
  useLayoutEffect(() => {
    settle();
    const area = rootRef.current?.parentElement;
    if (!area || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(settle);
    observer.observe(area);
    const box = messageArea(area);
    if (box) observer.observe(box);
    return () => {
      observer.disconnect();
      area.style.removeProperty("--perch");
    };
  }, [page, settle]);

  // It watches the pointer, and falls asleep when nothing happens for long.
  useEffect(() => {
    let frame = 0;
    let timer = setTimeout(() => setAsleep(true), SLEEPS_AFTER);
    const stir = () => {
      setAsleep(false);
      clearTimeout(timer);
      timer = setTimeout(() => setAsleep(true), SLEEPS_AFTER);
    };
    const look = (event: globalThis.PointerEvent) => {
      stir();
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const root = rootRef.current;
        if (!root) return;
        const box = root.getBoundingClientRect();
        const x = event.clientX - (box.left + box.width / 2);
        const y = event.clientY - (box.top + box.height / 2);
        const far = Math.max(1, Math.hypot(x, y));
        root.style.setProperty("--look-x", (x / far).toFixed(2));
        root.style.setProperty("--look-y", (y / far).toFixed(2));
        // Sixteen ways to look: in between, nothing needs drawing again.
        const sixteenth = Math.PI / 8;
        setAngle(Math.round(Math.atan2(y, x) / sixteenth) * sixteenth);
      });
    };
    window.addEventListener("pointermove", look);
    window.addEventListener("keydown", stir);
    return () => {
      window.removeEventListener("pointermove", look);
      window.removeEventListener("keydown", stir);
      cancelAnimationFrame(frame);
      clearTimeout(timer);
    };
  }, []);

  // Carrying it, and letting go: it glides on, bumps off the edges and stays.
  const drag = useRef<{ from: Point; grip: Point; trail: Array<Point & { at: number }> } | null>(null);
  const carried = useRef(false);
  const glide = useRef(0);
  useEffect(() => () => cancelAnimationFrame(glide.current), []);
  const keepPlace = () => {
    const root = rootRef.current;
    const area = root?.parentElement;
    if (!root || !area) return;
    changePet({
      place: {
        x: position.current.x / Math.max(1, area.clientWidth - root.offsetWidth),
        y: position.current.y / Math.max(1, area.clientHeight - root.offsetHeight),
      },
    });
  };
  const press = (event: PointerEvent<HTMLButtonElement>) => {
    if (event.button !== 0) return;
    cancelAnimationFrame(glide.current);
    setGliding(false);
    const from = { x: event.clientX, y: event.clientY };
    drag.current = {
      from,
      grip: { x: from.x - position.current.x, y: from.y - position.current.y },
      trail: [],
    };
    carried.current = false;
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const stroke = useRef({ at: 0, far: 0 });
  const pull = (event: PointerEvent<HTMLButtonElement>) => {
    const { current } = drag;
    if (!current) {
      // Back and forth over it without pressing: it likes that.
      const now = performance.now();
      if (now - stroke.current.at > 400) stroke.current.far = 0;
      stroke.current = {
        at: now,
        far: stroke.current.far + Math.abs(event.movementX) + Math.abs(event.movementY),
      };
      if (stroke.current.far > size * 2.4) {
        stroke.current.far = 0;
        setStroked(true);
      }
      return;
    }
    const point = { x: event.clientX, y: event.clientY };
    if (
      !carried.current &&
      Math.hypot(point.x - current.from.x, point.y - current.from.y) < DRAG_FROM
    ) {
      return;
    }
    if (!carried.current) {
      carried.current = true;
      setHeld(true);
      setOpen(false);
    }
    current.trail = [
      ...current.trail.filter((one) => event.timeStamp - one.at < 90),
      { ...point, at: event.timeStamp },
    ];
    const pace = event.movementX;
    if (Math.abs(pace) > 1) setHeading(pace > 0 ? "right" : "left");
    move({ x: point.x - current.grip.x, y: point.y - current.grip.y });
  };
  const release = (event: PointerEvent<HTMLButtonElement>) => {
    const { current } = drag;
    drag.current = null;
    if (!current || !carried.current) return;
    setHeld(false);
    setHeading(null);
    const first = current.trail[0];
    const span = first ? event.timeStamp - first.at : 0;
    let vx = span > 0 ? (event.clientX - first.x) / span : 0;
    let vy = span > 0 ? (event.clientY - first.y) / span : 0;
    if (still || Math.hypot(vx, vy) < 0.35) {
      keepPlace();
      return;
    }
    let last = performance.now();
    const swim = (now: number) => {
      const area = rootRef.current?.parentElement;
      if (!area) return;
      const step = Math.min(40, now - last);
      last = now;
      const next = { x: position.current.x + vx * step, y: position.current.y + vy * step };
      move(next);
      if (Math.abs(position.current.x - next.x) > 0.5) vx *= -0.55;
      if (Math.abs(position.current.y - next.y) > 0.5) vy *= -0.55;
      const drift = 0.9965 ** step;
      vx *= drift;
      vy *= drift;
      if (Math.hypot(vx, vy) > 0.03) {
        glide.current = requestAnimationFrame(swim);
        return;
      }
      setGliding(false);
      keepPlace();
    };
    setGliding(true);
    glide.current = requestAnimationFrame(swim);
  };
  const steer = (event: KeyboardEvent<HTMLButtonElement>) => {
    const step = { ArrowLeft: [-16, 0], ArrowRight: [16, 0], ArrowUp: [0, -16], ArrowDown: [0, 16] }[
      event.key
    ];
    if (!step) return;
    event.preventDefault();
    move({ x: position.current.x + step[0], y: position.current.y + step[1] });
    keepPlace();
  };
  useEffect(() => {
    if (!stroked) return;
    const timer = setTimeout(() => setStroked(false), 1800);
    return () => clearTimeout(timer);
  }, [stroked]);

  // It speaks only of a Session that needs someone or has just finished, and
  // never of the one on screen.
  const pressing = news.filter(
    (thread) =>
      !viewed.includes(thread.id) &&
      ["waiting", "failed", "done"].includes(moods.get(thread.id) ?? ""),
  );
  const [told, setTold] = useState<ReadonlySet<string>>(
    () => new Set(pressing.map((thread) => `${thread.id}:${moods.get(thread.id)}`)),
  );
  const keys = pressing.map((thread) => `${thread.id}:${moods.get(thread.id)}`);
  const fresh = pressing.find((_, index) => !told.has(keys[index]));
  // Where every spot holds a control, it waits until the user is back.
  const saying = open || small ? undefined : fresh;
  const sayingKey = saying && `${saying.id}:${moods.get(saying.id)}`;
  useEffect(() => {
    if (!sayingKey) return;
    const timer = setTimeout(
      () => setTold((known) => new Set([...known, sayingKey])),
      SAYS_FOR,
    );
    return () => clearTimeout(timer);
  }, [sayingKey]);

  const state: PetState = held
    ? "held"
    : stroked
      ? "happy"
      : mood === "idle" && asleep
        ? "asleep"
        : petState(mood);
  const name =
    pet?.name || preferences.name || t("pet.lanternfish", "Lanternfish");
  const summary = [
    waiting.length &&
      t("pet.summary.waiting", "{{count}} waiting for you", { count: waiting.length }),
    working.length && t("pet.summary.working", "{{count}} working", { count: working.length }),
  ]
    .filter(Boolean)
    .join(t("pet.summary.and", ", "));

  return (
    <div
      ref={rootRef}
      className={styles.companion}
      data-small={small || undefined}
      data-held={held || undefined}
      data-gliding={gliding || undefined}
      data-up={side.up || undefined}
      data-above={side.above || undefined}
      data-left={side.left || undefined}
      style={{ width: size, height: size }}
    >
      {/* One small fish follows for each further Session at work. */}
      {working.slice(1, 5).map((thread, index) => (
        <span className={styles.fry} data-place={index} key={thread.id} aria-hidden="true">
          <Lanternfish
            state="working"
            color={colors.get(thread.projectId) ?? preferences.color}
            still={still}
          />
        </span>
      ))}
      <button
        type="button"
        className={styles.body}
        aria-label={
          summary
            ? t("pet.labelNews", "{{name}}: {{summary}}", { name, summary })
            : t("pet.label", "{{name}}, your companion", { name })
        }
        aria-haspopup="dialog"
        aria-expanded={open}
        title={summary || name}
        onPointerDown={press}
        onPointerMove={pull}
        onPointerUp={release}
        onPointerCancel={release}
        onKeyDown={steer}
        onClick={() => {
          if (carried.current) {
            carried.current = false;
            return;
          }
          setOpen((current) => !current);
        }}
      >
        <PetSprite
          runtime={runtime}
          pet={pet}
          color={preferences.color}
          extra={preferences.extra}
          state={state}
          heading={heading}
          angle={angle}
        />
        {waiting.length ? <b aria-hidden="true">{waiting.length}</b> : null}
      </button>

      <div className={styles.words} role="status">
        {saying ? (
          <button
            type="button"
            className={styles.bubble}
            data-mood={moods.get(saying.id)}
            onClick={() => {
              if (sayingKey) setTold((known) => new Set([...known, sayingKey]));
              if (moods.get(saying.id) === "waiting") setOpen(true);
              else onOpenThread(saying.id);
            }}
          >
            <strong>{sessionTitle(saying.title, t)}</strong>
            <span>
              {t(
                `mood.${moods.get(saying.id)}`,
                MOOD_LABELS[moods.get(saying.id) ?? "idle"],
              )}
            </span>
          </button>
        ) : null}
      </div>

      {open ? (
        <Dialog
          className={styles.card}
          label={name}
          dismissOnPressOutside={rootRef}
          onClose={() => setOpen(false)}
        >
          <header>
            <strong>{name}</strong>
            <button
              type="button"
              aria-label={t("pet.customize", "Customize the companion")}
              title={t("pet.customize", "Customize the companion")}
              onClick={() => {
                setOpen(false);
                onCustomize();
              }}
            >
              <Palette size={15} />
            </button>
            {place ? (
              <button
                type="button"
                aria-label={t("pet.putBack", "Back to its usual place")}
                title={t("pet.putBack", "Back to its usual place")}
                onClick={() => changePet({ place: null })}
              >
                <Undo2 size={15} />
              </button>
            ) : null}
            <button
              type="button"
              aria-label={t("pet.hide", "Hide the companion")}
              title={t("pet.hideHint", "Hide it; Settings brings it back")}
              onClick={() => changePet({ pet: "" })}
            >
              <EyeOff size={15} />
            </button>
          </header>
          <div className={styles.news}>
            {news.length === 0 ? (
              <p>{t("pet.quiet", "No Session is working or waiting for you.")}</p>
            ) : (
              news.map((thread) => (
                <SessionNote
                  key={thread.id}
                  thread={thread}
                  project={projects.find((project) => project.id === thread.projectId)}
                  mood={moods.get(thread.id) ?? "idle"}
                  approvals={approvals.filter((approval) => approval.threadId === thread.id)}
                  busy={busy}
                  onRespond={(id, decision) => void respond(id, decision)}
                  onOpen={() => {
                    setOpen(false);
                    onOpenThread(thread.id);
                  }}
                />
              ))
            )}
          </div>
        </Dialog>
      ) : null}
    </div>
  );
}
