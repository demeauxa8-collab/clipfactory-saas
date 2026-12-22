// Builds the pictures of the "judge ten clips" lab: for each clip, three openings and the
// body they share, cut from the licensed photos of the repository. No sound, no words:
// the page writes the captions itself, on the clock of _data/timing.ts.
//
//   node ops/agency-lab/openings.mjs [--force] [clip…]
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { secondsOf } from "../../apps/web/app/lab/judge/_data/timing.ts";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..");
const photos = join(root, "apps/web/public/media/podcast");
const out = join(here, "out");
const { clips } = JSON.parse(readFileSync(join(root, "apps/web/app/lab/judge/_data/clips.json"), "utf8"));
const force = process.argv.includes("--force");
const only = process.argv.slice(2).filter((arg) => !arg.startsWith("--"));
mkdirSync(out, { recursive: true });

const W = 540, H = 960, FPS = 25;
const SIZE = { "studio-host.jpg": [2400, 1920] };
const GRADE = {
  "studio-host.jpg": "eq=contrast=1.12:brightness=-0.05:saturation=1.06",
  "studio-wide.jpg": "eq=contrast=1.12:brightness=-0.03:saturation=1.1",
  "stage-close.jpg": "eq=contrast=1.1:brightness=0.05:saturation=1.18:gamma=1.16",
  "stage-wide.jpg": "eq=contrast=1.08:brightness=0.03:saturation=1.12:gamma=1.1",
};

function ffmpeg(args) {
  const run = spawnSync("ffmpeg", ["-hide_banner", "-loglevel", "error", "-y", ...args], { encoding: "utf8" });
  if (run.status !== 0) throw new Error(run.stderr || "ffmpeg failed");
}
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

/** One 9:16 window of a photo, pushed in slowly. */
function shot([file, cx, cy, width], frames, look, index) {
  const [iw, ih] = SIZE[file] ?? [2880, 1920];
  const w = Math.round(width / 2) * 2;
  const h = Math.round((width * 16) / 18) * 2;
  const x = Math.round(clamp(cx * iw - w / 2, 0, iw - w));
  const y = Math.round(clamp(cy * ih - h / 2, 0, ih - h));
  const grade = look === "bw" ? "hue=s=0,eq=contrast=1.22:brightness=0.03:gamma=1.12" : GRADE[file];
  const zoom = index % 2 ? `1.07-0.06*on/${frames}` : `1+0.07*on/${frames}`;
  return `crop=${w}:${h}:${x}:${y},scale=${W * 3}:${H * 3}:flags=lanczos,${grade},` +
    `zoompan=z='${zoom}':x='iw/2-(iw/zoom/2)':y='ih/2.4-(ih/zoom/2.4)':d=${frames}:s=${W}x${H}:fps=${FPS},setsar=1`;
}

function film(target, shots, seconds, look) {
  if (existsSync(target) && !force) return;
  const total = Math.ceil(seconds * FPS);
  const inputs = [], chains = [];
  // An opening cuts once, early: the second picture lands before the second second.
  const share = (index) => (shots.length === 2 ? (index ? total - Math.round(total * 0.45) : Math.round(total * 0.45)) : Math.ceil(total / shots.length));
  shots.forEach((entry, index) => {
    inputs.push("-i", join(photos, entry[0]));
    chains.push(`[${index}:v]${shot(entry, share(index), look, index)}[s${index}]`);
  });
  chains.push(`${shots.map((_, index) => `[s${index}]`).join("")}concat=n=${shots.length}:v=1:a=0,format=yuv420p[v]`);
  ffmpeg([...inputs, "-filter_complex", chains.join(";"), "-map", "[v]", "-frames:v", String(total), "-r", String(FPS),
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "25", "-g", "12", "-movflags", "+faststart", target]);
}

for (const clip of clips) {
  if (only.length && !only.includes(clip.id)) continue;
  clip.starts.forEach((start, index) => {
    const name = join(out, `j-${clip.id}-${"abc"[index]}`);
    film(`${name}.mp4`, start.shots, secondsOf(start.say), clip.look);
    if (force || !existsSync(`${name}.jpg`)) ffmpeg(["-ss", "0.5", "-i", `${name}.mp4`, "-frames:v", "1", "-q:v", "3", `${name}.jpg`]);
  });
  const body = join(out, `j-${clip.id}-r.mp4`);
  film(body, clip.shots, secondsOf(clip.rest), clip.look);
  const strip = join(out, `j-${clip.id}-strip.jpg`);
  const seconds = secondsOf(clip.starts[0].say) + secondsOf(clip.rest);
  if (force || !existsSync(strip))
    ffmpeg(["-i", join(out, `j-${clip.id}-a.mp4`), "-i", body, "-filter_complex",
      `[0:v][1:v]concat=n=2:v=1:a=0,fps=12/${seconds.toFixed(3)},scale=108:192,tile=12x1[v]`, "-map", "[v]", "-frames:v", "1", "-q:v", "3", strip]);
  console.log(clip.id, clip.starts.map((start) => secondsOf(start.say).toFixed(1)).join(" / "), `+ ${secondsOf(clip.rest).toFixed(1)} s`);
}
