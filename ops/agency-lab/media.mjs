// Builds the fictional clips the agency lab plays: licensed photos of the repository,
// slow zoom, burned-in captions, no sound. Output is ignored by git.
//
//   node ops/agency-lab/media.mjs            (needs ffmpeg with libass)
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..");
const photos = join(root, "apps/web/public/media/podcast");
const out = join(here, "out");
const clips = JSON.parse(readFileSync(join(root, "apps/web/app/lab/agency/_data/clips.json"), "utf8"));

const W = 540, H = 960, FPS = 25;
const WORDS_PER_SECOND = 2.6;
const FONT = process.env.LAB_FONT ?? "Arial Black";
mkdirSync(out, { recursive: true });

function ffmpeg(args) {
  const run = spawnSync("ffmpeg", ["-hide_banner", "-loglevel", "error", "-y", ...args], { encoding: "utf8" });
  if (run.status !== 0) throw new Error(run.stderr || "ffmpeg failed");
}

const stamp = (s) => {
  const c = Math.round(s * 100);
  return `0:${String(Math.floor(c / 6000)).padStart(2, "0")}:${String(Math.floor(c / 100) % 60).padStart(2, "0")}.${String(c % 100).padStart(2, "0")}`;
};

/** Two or three words at a time, the spoken one highlighted, like the clips people know. */
function captions(text) {
  const words = text.split(/\s+/).reduce((list, word) => {
    // French punctuation stays with the word before it.
    if (/^[:;?!»]+$/.test(word) && list.length) list[list.length - 1] += ` ${word}`;
    else list.push(word);
    return list;
  }, []);
  const lines = [];
  for (let i = 0; i < words.length; ) {
    let n = 1;
    while (n < 3 && i + n < words.length && !/[.:,!?]$/.test(words[i + n - 1]) && words.slice(i, i + n + 1).join(" ").length <= 14) n++;
    lines.push(words.slice(i, i + n));
    i += n;
  }
  const events = [];
  let t = 0.2;
  for (const line of lines) {
    for (let k = 0; k < line.length; k++) {
      const next = t + 1 / WORDS_PER_SECOND + (/[.!?]$/.test(line[k]) ? 0.18 : 0);
      const shown = line.map((w, j) => (j === k ? `{\\c&H4DE1FF&}${w}{\\c&HFFFFFF&}` : w)).join(" ");
      events.push(`Dialogue: 0,${stamp(t)},${stamp(next)},C,,0,0,0,,${shown}`);
      t = next;
    }
  }
  const ass = `[Script Info]\nPlayResX: ${W}\nPlayResY: ${H}\nWrapStyle: 0\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\nStyle: C,${FONT},57,&H00FFFFFF,&H00101010,&H00000000,1,1,6,0,2,28,28,236\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n${events.join("\n")}\n`;
  return { ass, length: t + 0.4 };
}

const cover = (w, h, cx, cy, zoom) =>
  `scale=w='max(${w * zoom},${h * zoom}*iw/ih)':h=-2,crop=${w}:${h}:x='clip(iw*${cx}-${w / 2},0,iw-${w})':y='clip(ih*${cy}-${h / 2},0,ih-${h})',setsar=1`;
const push = (frames, w, h) =>
  `zoompan=z='1+0.07*on/${frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=${frames}:s=${w}x${h}:fps=${FPS}`;

for (const clip of clips) {
  const target = join(out, `${clip.id}.mp4`);
  if (existsSync(target) && !process.argv.includes("--force")) continue;
  const { ass, length } = captions(clip.text);
  const subs = join(out, `${clip.id}.ass`);
  writeFileSync(subs, ass);
  const inputs = [], chains = [], labels = [];
  const frames = Math.ceil((length / clip.shots.length) * FPS);
  clip.shots.forEach((shot, i) => {
    const add = (file) => inputs.push("-i", join(photos, file)) / 2 - 1;
    if (shot[0] === "split") {
      const a = add(shot[1]), b = add(shot[3]);
      chains.push(`[${a}:v]${cover(W * 2, H, shot[2], 0.42, 1)},${push(frames, W, H / 2)}[a${i}]`);
      chains.push(`[${b}:v]${cover(W * 2, H, shot[4], 0.42, 1)},${push(frames, W, H / 2)}[b${i}]`);
      chains.push(`[a${i}][b${i}]vstack[s${i}]`);
    } else if (shot[0] === "fit") {
      const a = add(shot[1]);
      chains.push(`[${a}:v]split[f${i}][g${i}]`);
      chains.push(`[g${i}]${cover(W, H, 0.5, 0.5, 1)},boxblur=24:2,eq=brightness=-0.12,${push(frames, W, H)}[bg${i}]`);
      chains.push(`[f${i}]scale=${W * 3}:-2,${push(frames, W, Math.round((W * 2) / 3 / 2) * 2)}[fg${i}]`);
      chains.push(`[bg${i}][fg${i}]overlay=0:(H-h)/2-40[s${i}]`);
    } else {
      const a = add(shot[0]);
      chains.push(`[${a}:v]${cover(W * 2, H * 2, shot[1], shot[2], shot[3])},${push(frames, W, H)}[s${i}]`);
    }
    labels.push(`[s${i}]`);
  });
  chains.push(`${labels.join("")}concat=n=${labels.length}:v=1:a=0,ass='${subs.replace(/[:\\']/g, "\\$&")}',format=yuv420p[v]`);
  ffmpeg([...inputs, "-filter_complex", chains.join(";"), "-map", "[v]", "-t", String(length), "-r", String(FPS),
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-g", "50", "-movflags", "+faststart", target]);
  // The poster shows words, as a thumbnail of the finished clip does.
  ffmpeg(["-ss", "1.1", "-i", target, "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "4", join(out, `${clip.id}.jpg`)]);
  rmSync(subs);
  console.log(clip.id, `${length.toFixed(1)} s`);
}

for (const [name, photo] of [["src-studio", "studio-wide.jpg"], ["src-stage", "stage-close.jpg"]])
  ffmpeg(["-i", join(photos, photo), "-vf", "scale=640:360:force_original_aspect_ratio=increase,crop=640:360", "-q:v", "4", join(out, `${name}.jpg`)]);
