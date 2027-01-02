import { ApiError } from "@/lib/api";

/** Nothing received for this long: the connection is gone, whatever the phone still says. */
const SILENCE_MS = 20_000;

type Device = Pick<Navigator, "userAgent" | "maxTouchPoints"> & Partial<Pick<Navigator, "canShare">>;

/**
 * Whether a film leaves through the sheet Apple opens on a file. Safari puts a download in Files,
 * away from Photos and from every app that posts; that sheet holds « Enregistrer la vidéo »,
 * TikTok and Instagram. Elsewhere a download already lands where people look for it.
 */
export function leavesByTheSheet(device: Device): boolean {
  // An iPad says it is a Mac, but no Mac has a touch screen.
  const apple =
    /iPhone|iPad|iPod/.test(device.userAgent) ||
    (device.userAgent.includes("Macintosh") && device.maxTouchPoints > 1);
  return apple && Boolean(device.canShare?.({ files: [new File([], "clip.mp4", { type: "video/mp4" })] }));
}

/** Brings a film into the page, since the sheet only takes a file that is there in full. */
export async function bringClip(url: string, onProgress: (percent: number) => void): Promise<File> {
  const gone = new AbortController();
  let silence = setTimeout(() => gone.abort(), SILENCE_MS);
  try {
    const response = await fetch(url, { signal: gone.signal });
    if (!response.ok || !response.body) throw new ApiError(`HTTP ${response.status}`, response.status);
    const total = Number(response.headers.get("content-length"));
    const reader = response.body.getReader();
    const parts: BlobPart[] = [];
    let received = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      clearTimeout(silence);
      silence = setTimeout(() => gone.abort(), SILENCE_MS);
      parts.push(value);
      received += value.length;
      if (total) onProgress(Math.floor((100 * received) / total));
    }
    const name = new URL(url).searchParams.get("dl") ?? "clip.mp4";
    return new File(parts, name, { type: "video/mp4" });
  } catch (caught) {
    // Told as what it is, a connection that dropped, not as an unknown problem.
    throw gone.signal.aborted ? new TypeError("clip_silent") : caught;
  } finally {
    clearTimeout(silence);
  }
}
