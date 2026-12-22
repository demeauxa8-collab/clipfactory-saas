import type { Clip } from "@/components/agency/types";

/** The clips of a sort, by long video, in the order the videos came. */
export function byVideo(batch: Clip[]) {
  const groups: { video: string; seconds: number | undefined; clips: Clip[] }[] = [];
  for (const clip of batch) {
    const group = groups.find((entry) => entry.video === clip.video);
    if (group) group.clips.push(clip);
    else groups.push({ video: clip.video, seconds: clip.videoSeconds, clips: [clip] });
  }
  return groups;
}

/** First and last sentence of what is said: where a clip is won or lost. */
export function ends(said: string | undefined) {
  const sentences = said?.match(/[^.!?…]+[.!?…]+(\s|$)/g)?.map((part) => part.trim()) ?? [];
  if (sentences.length === 0) return null;
  return { first: sentences[0]!, last: sentences[sentences.length - 1]!, middle: sentences.slice(1, -1) };
}
