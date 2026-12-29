// The picture people see when a page is shared: its title, and the one idea of the page
// drawn from what the site already shows. A page without one is shared with the home's.
//
//   npm run dev -- --port 3100          (in another terminal)
//   node scripts/share-images.mjs http://localhost:3100 [/en /clipping-ia …]      all of them by default
//
// Writes public/media/share/<name>.jpg, 1200 × 630, in the site's own colours, font and
// logo. Needs Google Chrome. Prices are left out: a picture already shared cannot be
// corrected.

import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as wait } from "node:timers/promises";

import sharp from "sharp";

const [site, ...asked] = process.argv.slice(2);
const OUT = new URL("../public/media/share/", import.meta.url).pathname;
const CHROME = process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

const { guides } = JSON.parse(readFileSync(new URL("../content/guides.fr.json", import.meta.url), "utf8"));
const guide = (slug) => guides.find((item) => item.slug === slug);
const { turns, presets } = guide("clipper-un-podcast").demo;
const said = turns.flatMap((turn) => turn.units.map((unit) => unit.text));
const { start, end } = presets.find((preset) => preset.id === "strong");
/** How the first message of a guide begins. */
const hello = (slug) => guide(slug).demo.presets[0].message[0];
/** The first cut of the beginner's guide and the good one, split at what is ~~struck out~~. */
const [rough, clean] = guide("comment-faire-du-clipping").sections.flatMap(({ blocks }) => blocks).flatMap(({ take }) => take ?? []).map((take) => take.split("~~"));

/** What each picture draws, and how large its title can be beside it. */
const PICTURES = {
  "/": { idea: "link", size: 132, width: 780, file: "clipfactory" },
  "/en": { idea: "link", size: 144, width: 780, file: "clipfactory-en" },
  "/clipping-ia": { idea: "choice", size: 72, width: 450 },
  "/clipping-tools": { idea: "count", size: 96, width: 660 },
  "/guides/clipper-un-podcast": { idea: "cut", size: 84, width: 480, words: [said.slice(start - 2, start), said.slice(start, end + 1), [said[end + 1]]].map((part) => part.join(" ")) },
  "/guides/comment-faire-du-clipping": { idea: "cut", size: 80, width: 480, words: [rough[1], clean[0].trim(), clean[1]] },
  "/guides/transformer-une-video-youtube-en-shorts": { idea: "crop", size: 80, width: 490 },
  "/guides/brief-campagne-de-clipping": { idea: "brief", size: 80, width: 480, words: ["subject", "yes", "no"].map((id) => guide("brief-campagne-de-clipping").demo.lines.find((line) => line.id === id)) },
  "/guides/gagner-de-l-argent-avec-le-clipping": { idea: "gauge", size: 88, width: 500, words: ["plafond atteint", "payé", "pas assez de vues"] },
  "/guides/podcast-clipping-agency": { idea: "bars", size: 88, width: 520, words: ["Agency", "Freelancer", "Tool"] },
  "/guides/pourquoi-mon-clip-ne-perce-pas": { idea: "curve", size: 96, width: 480, words: [guide("pourquoi-mon-clip-ne-perce-pas").demo.shapes[1].lines.find((line) => line.cut).text] },
  "/guides/trouver-un-clippeur": { idea: "note", size: 96, width: 520, words: hello("trouver-un-clippeur").split(/(payés cette fois)/) },
  "/guides/creer-une-agence-de-clipping": { idea: "note", size: 88, width: 520, words: hello("creer-une-agence-de-clipping").replace(/ de ton live.*/, ".").split(/(trois clips)/) },
  "/guides/clipper-un-live-twitch": { idea: "cut", size: 78, width: 490, words: guide("clipper-un-live-twitch").demo.turns[0].units.map((unit) => unit.text) },
  "/guides/percer-sur-twitch": { idea: "curve", size: 84, width: 480, words: [guide("percer-sur-twitch").demo.shapes[1].lines.find((line) => line.cut).text] },
  "/guides/trouver-des-clients-agence-clipping": { idea: "brief", size: 76, width: 480, words: guide("trouver-des-clients-agence-clipping").demo.lines.slice(0, 3) },
  "/guides/clip-refuse-campagne-clipping": { idea: "brief", size: 76, width: 480, words: guide("clip-refuse-campagne-clipping").demo.lines.slice(0, 3) },
};

/** Runs in the page. */
async function compose({ idea, size, width, words }) {
  const site = document.querySelector("[data-site]");
  const brand = document.querySelector("header a").cloneNode(true);
  const title = document.querySelector("main h1").cloneNode(true);
  // “tu tranches” and “où sortir” stay on one line.
  title.innerHTML = title.innerHTML.replace(/, (\S+) (\S+)$/, ", $1\u00a0$2");
  const drawing = Object.assign(document.createElement("div"), { className: idea });
  const picture = (src) => Object.assign(new Image(), { src });
  const clip = (name) => picture(`/media/looks/${site.lang}/${name}.webp`);
  const draw = {
    // “Un lien.” is drawn as one, beside the first clip the page shows, whatever is switched on.
    link() {
      const [first] = title.children;
      first.innerHTML = `<u>${first.textContent.slice(0, -1)}</u>.`;
      const shown = [...document.querySelectorAll("main img")]
        .map((image) => new URL(image.currentSrc || image.src, location.href))
        .map((url) => url.searchParams.get("url") ?? url.pathname);
      drawing.append(picture(shown.find((path) => /\/media\/looks\/\w+\/(open-1|\w+-karaoke)/.test(path))));
    },
    // Two versions of one clip: one is kept.
    choice: () => drawing.append(clip("open-1-large"), clip("open-2-large")),
    // Thirty clips received, six posted.
    count() {
      const posted = { 2: "open-1", 7: "clip-2", 15: "open-2", 18: "a-surligne", 22: "clip-3", 29: "b-etiquettes" };
      for (let i = 0; i < 30; i++) drawing.append(posted[i] ? clip(posted[i]) : document.createElement("i"));
    },
    // Where a clip comes in, and where it goes out.
    cut: () => words.forEach((part, i) => drawing.append(Object.assign(document.createElement(i === 1 ? "mark" : "span"), { textContent: part }), " ")),
    // The vertical frame on the wide picture.
    crop() {
      const kept = document.createElement("span");
      kept.append(picture("/media/podcast/stage-wide.jpg"));
      drawing.append(picture("/media/podcast/stage-wide.jpg"), kept);
    },
    // A brief filled in. What it refuses is the line to write first.
    brief: () => words.forEach(({ id, label, text }) => {
      const line = drawing.appendChild(document.createElement(id === "no" ? "mark" : "p"));
      line.append(Object.assign(document.createElement("small"), { textContent: label }), text);
    }),
    // A clip is paid between a minimum and a ceiling.
    gauge() {
      const paid = document.createElement("span");
      paid.append(clip("open-1-large"));
      drawing.append(clip("open-1-large"), paid, ...words.map((word) => Object.assign(document.createElement("p"), { textContent: word })));
    },
    // The same month from an agency, a freelancer and our tool: the first row of the page's chart, the last but two, the last.
    bars() {
      const totals = [...document.querySelectorAll("main li [style*='--upto']")].map((bar) => Number(bar.style.getPropertyValue("--upto")));
      [totals[0], totals.at(-3), totals.at(-1)].forEach((total, i) => {
        const bar = document.createElement("i");
        bar.style.width = `${(total / totals[0]) * 100}%`;
        drawing.append(Object.assign(document.createElement("p"), { textContent: words[i] }), bar);
      });
    },
    // The curve that falls halfway, and the sentence it falls on.
    curve: () => drawing.append(document.querySelectorAll("main [role='group'] svg")[1].cloneNode(true), Object.assign(document.createElement("del"), { textContent: words[0] })),
    // How the first message to a clipper begins.
    note: () => drawing.appendChild(document.createElement("p")).append(...words.map((part, i) => Object.assign(document.createElement(i === 1 ? "b" : "span"), { textContent: part }))),
  };
  draw[idea]();
  await Promise.all([...drawing.querySelectorAll("img")].map((image) => image.decode()));

  const style = document.createElement("style");
  style.textContent = `
    html, body { overflow: hidden !important }
    nextjs-portal { display: none !important }
    #share { position: fixed; inset: 0; z-index: 9999; background: var(--color-background); color: var(--color-foreground); font-family: var(--font-sans) }
    #share, #share * { animation: none !important; transition: none !important }
    #share > * { position: absolute }
    #share > a { top: calc(48px / 2.5); left: calc(48px / 2.5); zoom: 2.5; min-height: 0; padding: 0; color: inherit; line-height: 1 }
    #share > h1 { bottom: 48px; left: ${48 - size * 0.045}px; max-width: ${width}px; margin: 0; color: inherit; font: 700 ${size}px/0.98 var(--font-sans); letter-spacing: -0.045em; text-wrap: balance }
    #share > h1 * { color: inherit; font: inherit; letter-spacing: inherit }
    #share > div { top: 48px; right: 48px; height: 534px }
    #share img { display: block; max-width: none; object-fit: cover }
    #share .link, #share .choice { display: flex; gap: 36px }
    #share .link img, #share .choice img { width: 300px; height: 534px; border-radius: 30px }
    .link ~ h1 > span { display: block }
    /* The line runs from the stem of the first letter to the end of the last one, not from edge to edge of the text box. */
    #share u { background: linear-gradient(var(--color-action) 0 0) 0.045em calc(100% - 0.1em) / calc(100% - 0.08em) 0.07em no-repeat;
      color: var(--color-action); text-decoration: none }
    #share:lang(en) u { background-size: calc(100% - 0.01em) 0.07em }
    #share .choice img:first-child { outline: 6px solid var(--color-action); outline-offset: 6px }
    #share .choice img + img { opacity: 0.4; filter: grayscale(1) }
    #share .count { display: grid; grid-template-columns: repeat(6, 54px); grid-auto-rows: 96px; gap: 13.5px }
    #share .count > * { width: 54px; height: 96px; border-radius: 6px; background: var(--color-border) }
    #share .cut { width: 584px; color: var(--color-tick); font-size: 32px; line-height: 1.5; letter-spacing: -0.01em }
    #share mark { padding: 5px 0; border: solid var(--color-action); border-width: 0 5px; background: var(--color-primary-soft); color: var(--color-foreground) }
    #share .crop { right: 0; width: 640px }
    #share .crop img { width: 950px; height: 534px }
    #share .crop > img { border-radius: 24px; opacity: 0.32 }
    #share .crop span { position: absolute; inset: 0 auto 0 192px; width: 300px; overflow: hidden; border-radius: 30px; outline: 6px solid var(--color-action); outline-offset: 6px }
    #share .crop span img { margin-left: -192px }
    #share .brief { display: flex; flex-direction: column; justify-content: space-between; width: 584px; font-size: 34px; line-height: 1.24; letter-spacing: -0.015em }
    #share .brief > * { margin: 0; padding: 20px 28px 24px; border-radius: 24px; background: var(--color-rail) }
    #share .brief small { display: block; margin-bottom: 8px; color: var(--color-muted-foreground); font-size: 24px }
    #share .brief mark { border: 0; background: var(--color-primary-soft); outline: 6px solid var(--color-action); outline-offset: -6px }
    #share .gauge img { width: 300px; height: 534px }
    #share .gauge > img { border-radius: 30px; opacity: 0.4; filter: grayscale(1) }
    #share .gauge span { position: absolute; inset: 118px 0 82px; overflow: hidden; border-radius: 16px; outline: 6px solid var(--color-action); outline-offset: 6px }
    #share .gauge span img { margin-top: -118px }
    #share .gauge p { position: absolute; right: 336px; display: flex; align-items: center; margin: 0; color: var(--color-muted-foreground); font-size: 32px; letter-spacing: -0.015em; white-space: nowrap }
    #share .gauge p:nth-of-type(1) { top: 0; height: 112px }
    #share .gauge p:nth-of-type(2) { inset: 118px 336px 82px auto; color: var(--color-foreground); font-weight: 700 }
    #share .gauge p:nth-of-type(3) { bottom: 0; height: 76px }
    #share .bars { display: grid; grid-template-rows: repeat(3, auto 1fr); gap: 12px; width: 520px }
    #share .bars p { margin: 0; color: var(--color-muted-foreground); font-size: 32px; line-height: 1.2; letter-spacing: -0.015em }
    #share .bars p:nth-of-type(n + 2) { margin-top: 20px }
    #share .bars i { border-radius: 16px; background: var(--color-tick) }
    #share .bars i:last-child { background: var(--color-action) }
    #share .curve { display: grid; grid-template-rows: minmax(0, 1fr) auto; gap: 40px; width: 584px; color: var(--color-muted-foreground); font-size: 32px; line-height: 1.25; letter-spacing: -0.015em; text-align: center; text-wrap: balance }
    #share .curve svg { --drop: var(--color-action); box-sizing: border-box; width: 100%; height: 100%; padding: 6px; color: var(--color-foreground); stroke-width: 10px }
    #share .note { display: grid; align-items: end; box-sizing: border-box; width: 584px; padding: 44px; border-radius: 48px; background: var(--color-rail) }
    #share .note p { margin: 0; font-size: 56px; font-weight: 600; line-height: 1.16; letter-spacing: -0.025em }
    #share .note b { color: var(--color-action); font-weight: inherit }`;
  const card = document.createElement("div");
  card.id = "share";
  card.append(brand, drawing, title);
  document.head.append(style);
  site.append(card);
  await document.fonts.ready;
  // The last line of the title stands on the bottom edge of the drawing.
  const foot = title.appendChild(document.createElement("i"));
  foot.style.display = "inline-block";
  title.style.bottom = `${48 + foot.getBoundingClientRect().bottom - 582}px`;
  foot.remove();
}

const profile = mkdtempSync(join(tmpdir(), "share-images-"));
const port = 9300 + (process.pid % 90);
const chrome = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, "--hide-scrollbars", "about:blank"], { stdio: "ignore" });
try {
  let page;
  for (let i = 0; i < 50 && !page; i++) {
    await wait(200);
    page = await fetch(`http://127.0.0.1:${port}/json`).then(async (r) => (await r.json()).find((t) => t.type === "page"), () => undefined);
  }
  const socket = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((done) => (socket.onopen = done));
  const answers = new Map();
  socket.onmessage = ({ data }) => {
    const { id, result } = JSON.parse(data);
    answers.get(id)?.(result);
  };
  let sent = 0;
  const send = (method, params = {}) =>
    new Promise((done) => {
      answers.set(++sent, done);
      socket.send(JSON.stringify({ id: sent, method, params }));
    });

  mkdirSync(OUT, { recursive: true });
  await send("Emulation.setDeviceMetricsOverride", { width: 1200, height: 630, deviceScaleFactor: 1, mobile: false });
  for (const path of asked.length ? asked : Object.keys(PICTURES)) {
    const picture = PICTURES[path];
    if (!picture) throw new Error(`${path} has no picture of its own: it is shared with the home's`);
    await send("Page.navigate", { url: site + path });
    await wait(3000);
    const { exceptionDetails } = await send("Runtime.evaluate", { expression: `(${compose})(${JSON.stringify(picture)})`, awaitPromise: true });
    if (exceptionDetails) throw new Error(`${path}: ${exceptionDetails.exception?.description ?? exceptionDetails.text}`);
    await wait(400);
    const { data } = await send("Page.captureScreenshot", { format: "png" });
    const file = `${picture.file ?? path.split("/").at(-1)}.jpg`;
    const { size } = await sharp(Buffer.from(data, "base64")).jpeg({ quality: 84, mozjpeg: true }).toFile(join(OUT, file));
    console.log(`${file} ${Math.round(size / 1024)} KB`);
  }
  socket.close();
} finally {
  chrome.kill();
  await wait(400);
  rmSync(profile, { recursive: true, force: true, maxRetries: 8, retryDelay: 250 });
}
