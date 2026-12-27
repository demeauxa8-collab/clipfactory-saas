"use client";

// The first screen of the home page is a film. As the page goes down, it shrinks into the video of
// the app, and its upright frame leaves it to become the first clip. Nothing is held back: the page
// scrolls as fast as the reader does, and the same query in the stylesheet shows both, one under the
// other, on a phone or to someone who asked for less movement.

import { useMotionValueEvent, useScroll, useTransform } from "motion/react";
import * as React from "react";

import { useMedia } from "@/lib/use-media";

export type Box = { left: number; top: number; width: number; height: number };

/** The query of `.pin` in apple-edit-axis.module.css. */
const ROOM = "(min-width: 960px) and (min-height: 640px) and (min-aspect-ratio: 6/5) and (prefers-reduced-motion: no-preference)";
/** The corners of a picture in the app. */
const CORNER = 16;
/** How far down the words, the field and the strip of the film are gone. */
const FADED = 0.13;
/** The corner of a clip for its width, in pixels: --radius-clip, for what is not drawn by the style sheet. */
export const clipCorner = (width: number) => Math.min(width * 0.1, 32);

const mix = (from: number, to: number, at: number) => from + (to - from) * at;
/** How far `progress` is between two points of the way, slow at both ends. */
function leg(progress: number, start: number, end: number) {
  const x = Math.min(1, Math.max(0, (progress - start) / (end - start)));
  return x * x * (3 - 2 * x);
}

/** Where a box lies in the pinned screen, whatever moves it there. */
function boxIn(root: HTMLElement, element: HTMLElement): Box {
  let left = 0;
  let top = 0;
  for (let at: HTMLElement | null = element; at && at !== root; at = at.offsetParent as HTMLElement | null) {
    left += at.offsetLeft;
    top += at.offsetTop;
  }
  return { left, top, width: element.offsetWidth, height: element.offsetHeight };
}

export type Passage = ReturnType<typeof usePassage>;

export function usePassage(film: { width: number; height: number }, frame: Box) {
  const track = React.useRef<HTMLElement>(null);
  const screen = React.useRef<HTMLDivElement>(null);
  const videoPlace = React.useRef<HTMLDivElement>(null);
  const clipPlace = React.useRef<HTMLDivElement>(null);
  const moves = useMedia(ROOM);
  const [places, setPlaces] = React.useState<{ video: Box; clip: Box } | null>(null);
  /** What was written on the film can no longer be seen: a click there must not find its button. */
  const [faded, setFaded] = React.useState(false);
  /** The app has taken the place of the film. */
  const [arrived, setArrived] = React.useState(false);
  const [barOnFilm, setBarOnFilm] = React.useState(true);

  React.useLayoutEffect(() => {
    const [root, video, clip] = [screen.current, videoPlace.current, clipPlace.current];
    if (!root || !video || !clip) return;
    const measure = () => setPlaces({ video: boxIn(root, video), clip: boxIn(root, clip) });
    const observer = new ResizeObserver(measure);
    for (const element of [root, video, clip]) observer.observe(element);
    measure();
    return () => observer.disconnect();
  }, [film.width, film.height]);

  const { scrollY, scrollYProgress } = useScroll({ target: track, offset: ["start start", "end end"] });
  const travel = moves && places ? places : null;
  const at = (start: number, end: number) => (travel ? leg(scrollYProgress.get(), start, end) : 0);

  // The film has the shape of the window, the video of the app is 16:9: it covers its place, and what sticks out is cut.
  const filmBox = () => {
    if (!travel) return { left: 0, top: 0, scale: 1, cutX: 0, cutY: 0, corner: 0 };
    const way = at(0.06, 0.72);
    const { left, top, width, height } = travel.video;
    const end = Math.max(width / film.width, height / film.height);
    const [cutX, cutY] = [(film.width - width / end) / 2, (film.height - height / end) / 2];
    const scale = mix(1, end, way);
    return {
      left: (left - cutX * end) * way,
      top: (top - cutY * end) * way,
      scale,
      cutX: cutX * way,
      cutY: cutY * way,
      corner: (CORNER * Math.min(1, way * 4)) / scale,
    };
  };
  const filmTransform = useTransform(() => {
    const { left, top, scale } = filmBox();
    return `translate3d(${left}px, ${top}px, 0) scale(${scale})`;
  });
  const filmCut = useTransform(() => {
    const { cutX, cutY, corner } = filmBox();
    return `inset(${cutY}px ${cutX}px round ${corner}px)`;
  });
  const frameTransform = useTransform(() => {
    const way = at(0.1, 0.8);
    if (!travel) return "translate3d(0px, 0px, 0) scale(1)";
    const x = mix(frame.left, travel.clip.left, way) - frame.left;
    const y = mix(frame.top, travel.clip.top, way) - frame.top;
    return `translate3d(${x}px, ${y}px, 0) scale(${mix(1, travel.clip.width / frame.width, way)})`;
  });
  useMotionValueEvent(scrollYProgress, "change", (progress) => {
    setFaded(Boolean(travel) && progress > FADED);
    setArrived(Boolean(travel) && progress > 0.6);
    if (!travel) return;
    const { top, cutY, scale } = filmBox();
    setBarOnFilm(top + cutY * scale < 28);
  });
  useMotionValueEvent(scrollY, "change", (y) => {
    if (!travel) setBarOnFilm(y < film.height - 56);
  });
  React.useEffect(() => {
    if (moves) return;
    setFaded(false);
    setArrived(false);
  }, [moves]);

  return {
    refs: { track, screen, videoPlace, clipPlace },
    moves: Boolean(travel),
    faded,
    arrived,
    barOnFilm,
    filmTransform,
    filmCut,
    frameTransform,
    /** What the film carries fades first; its colours come up as it leaves the full screen. */
    written: useTransform(() => 1 - at(0, FADED)),
    colour: useTransform(() => at(0.04, 0.34)),
    /** The frame becomes the finished clip, lands on the clip of the app, and leaves it the place. */
    clip: useTransform(() => at(0.5, 0.74)),
    landed: useTransform(() => (travel ? at(0.82, 0.86) : 1)),
    frame: useTransform(() => 1 - at(0.88, 0.94)),
    words: useTransform(() => (travel ? at(0.56, 0.78) : 1)),
    others: useTransform(() => (travel ? at(0.7, 0.95) : 1)),
  };
}
