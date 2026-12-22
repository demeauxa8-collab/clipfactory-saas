import type { Metadata, Viewport } from "next";
import { notFound } from "next/navigation";
import { LabFrame } from "../../agency/_lab/frame";
import { Feed } from "../_judge/feed";
import { Lines } from "../_judge/lines";
import { Wall } from "../_judge/wall";
import "../_judge/judge.css";

export const metadata: Metadata = { title: "Juger dix clips", robots: { index: false, follow: false } };
export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover" };

const SCREENS = { feed: Feed, wall: Wall, lines: Lines };

/** Three ways to judge the same ten clips: one film, ten films, ten sentences. */
export default async function JudgePage({ params }: { params: Promise<{ direction: string }> }) {
  const { direction } = await params;
  const Screen = SCREENS[direction as keyof typeof SCREENS];
  if (!Screen) notFound();
  return (
    <LabFrame>
      <Screen />
    </LabFrame>
  );
}
