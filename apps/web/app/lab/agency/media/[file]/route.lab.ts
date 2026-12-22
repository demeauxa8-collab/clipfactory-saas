import { open, stat } from "node:fs/promises";
import { join } from "node:path";

/** Serves the clips built by ops/agency-lab/media.mjs. Exists only in development. */
const FOLDER = join(process.cwd(), "..", "..", "ops", "agency-lab", "out");
const TYPES: Record<string, string> = { mp4: "video/mp4", jpg: "image/jpeg" };

export async function GET(request: Request, { params }: { params: Promise<{ file: string }> }) {
  const { file } = await params;
  const match = /^[a-z0-9-]+\.(mp4|jpg)$/.exec(file);
  if (!match) return new Response(null, { status: 404 });
  const path = join(FOLDER, file);
  const info = await stat(path).catch(() => null);
  if (!info) return new Response("Run: node ops/agency-lab/media.mjs", { status: 404 });

  const range = /^bytes=(\d*)-(\d*)$/.exec(request.headers.get("range") ?? "");
  const start = range?.[1] ? Number(range[1]) : 0;
  const end = Math.min(range?.[2] ? Number(range[2]) : info.size - 1, info.size - 1);
  if (start > end) return new Response(null, { status: 416, headers: { "content-range": `bytes */${info.size}` } });
  const handle = await open(path);
  try {
    const bytes = new Uint8Array(end - start + 1);
    await handle.read(bytes, 0, bytes.length, start);
    return new Response(bytes, {
      status: range ? 206 : 200,
      headers: {
        "content-type": TYPES[match[1]!]!,
        "accept-ranges": "bytes",
        "content-length": String(bytes.length),
        "cache-control": "private, max-age=600",
        ...(range ? { "content-range": `bytes ${start}-${end}/${info.size}` } : {}),
      },
    });
  } finally {
    await handle.close();
  }
}
