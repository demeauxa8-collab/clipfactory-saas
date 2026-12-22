import type * as React from "react";
import type { Metadata, Viewport } from "next";
import { notFound } from "next/navigation";
import { LabFrame } from "../../agency/_lab/frame";
import { Feed } from "../_judge/feed";
import { FeedBack } from "../_judge/feed-back";
import { FeedThumb } from "../_judge/feed-thumb";
import { Lines } from "../_judge/lines";
import { LinesBack } from "../_judge/lines-back";
import { Wall } from "../_judge/wall";
import { WallBack } from "../_judge/wall-back";
import { WallThumb } from "../_judge/wall-thumb";
import "../_judge/judge.css";

export const metadata: Metadata = { title: "Juger dix clips", robots: { index: false, follow: false } };
export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover" };

type Scenes = { sort: React.ComponentType; back: React.ComponentType; thumb?: React.ComponentType };
/** Each screen before the client has seen the clips, after they answered (`?scene=back`), and after a thumb test. */
const SCREENS: Record<string, Scenes> = {
  feed: { sort: Feed, back: FeedBack, thumb: FeedThumb },
  wall: { sort: Wall, back: WallBack, thumb: WallThumb },
  lines: { sort: Lines, back: LinesBack },
};

/** Three ways to judge the same ten clips: one film, ten films, ten sentences. */
export default async function JudgePage({
  params,
  searchParams,
}: {
  params: Promise<{ direction: string }>;
  searchParams: Promise<{ scene?: string }>;
}) {
  const [{ direction }, { scene }] = await Promise.all([params, searchParams]);
  const screens = SCREENS[direction];
  if (!screens) notFound();
  const Screen = scene === "back" ? screens.back : (scene === "thumb" && screens.thumb) || screens.sort;
  return (
    <LabFrame>
      <div data-judge={direction}>
        <Screen />
      </div>
    </LabFrame>
  );
}
