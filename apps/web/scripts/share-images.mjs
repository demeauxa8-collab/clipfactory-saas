// The picture people see when a page is shared: its title over its own demonstration.
// The home's stands for every page without one: its first sentence beside its first clip.
//
//   npm run dev -- --port 3100          (in another terminal)
//   node scripts/share-images.mjs http://localhost:3100 / /en /clipping-ia /guides/clipper-un-podcast
//
// Writes public/media/share/<name>.jpg, 1200 × 630, in the site's own colours, font and
// logo. Needs Google Chrome. Prices are left out: a picture already shared cannot be
// corrected.

import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as wait } from "node:timers/promises";

import sharp from "sharp";

const [site, ...paths] = process.argv.slice(2);
const OUT = new URL("../public/media/share/", import.meta.url).pathname;
const CHROME = process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

const HOMES = { "/": "clipfactory", "/en": "clipfactory-en" };

/** Runs in the page: keeps the logo, the title, and what the page has to show. */
async function compose(home) {
  const site = document.querySelector("[data-site]");
  const main = document.querySelector("main");
  const brand = document.querySelector("header a").cloneNode(true);
  const title = main.querySelector("h1").cloneNode(true);
  let shown = main.querySelector('[class*="stage_stage"]') ?? main.querySelector("section");
  if (home) {
    // “Un lien.” is drawn as one. The clip is the first one the page shows, whatever is switched on.
    const [first] = title.children;
    first.innerHTML = `<u>${first.textContent.slice(0, -1)}</u>.`;
    const still = [...main.querySelectorAll("img")]
      .map((image) => new URL(image.currentSrc || image.src, location.href))
      .map((url) => url.searchParams.get("url") ?? url.pathname)
      .find((path) => /\/media\/looks\/\w+\/(open-1|\w+-karaoke)/.test(path));
    shown = Object.assign(new Image(), { src: still });
    await shown.decode();
  }
  const style = document.createElement("style");
  style.textContent = `
    html, body { overflow: hidden !important }
    #share { position: fixed; inset: 0; z-index: 9999; display: flex; flex-direction: column; gap: 32px;
      padding: 44px 56px 0; background: var(--color-background); color: var(--color-foreground); font-family: var(--font-sans) }
    #share, #share * { animation: none !important; transition: none !important }
    #share > a { zoom: 1.8; align-self: flex-start; min-height: 0; padding: 0; color: inherit; line-height: 1 }
    #share > h1 { max-width: 1088px; margin: 0; color: inherit; font: 700 68px/1.02 var(--font-sans); letter-spacing: -0.035em }
    #share > h1 * { color: inherit; font: inherit; letter-spacing: inherit }
    #share > :last-child { flex: none; width: 1088px; max-width: none; margin: 0 }
    #share.home { padding: 0 }
    #share.home > * { position: absolute }
    #share.home > a { zoom: 2.5; top: calc(48px / 2.5); left: calc(48px / 2.5) }
    #share.home > h1 { bottom: 48px; left: 42px; max-width: 780px; font-size: 132px; line-height: 0.98; letter-spacing: -0.045em }
    #share.home:lang(en) > h1 { font-size: 144px }
    #share.home > h1 > span { display: block }
    /* The line runs from the stem of the first letter to the end of the last one, not from edge to edge of the text box. */
    #share.home u { background: linear-gradient(var(--color-action) 0 0) 0.045em calc(100% - 0.1em) / calc(100% - 0.08em) 0.07em no-repeat;
      color: var(--color-action); text-decoration: none }
    #share.home:lang(en) u { background-size: calc(100% - 0.01em) 0.07em }
    #share.home > img { top: 48px; right: 48px; width: 300px; height: 534px; border-radius: 30px }
    #share header, #share [class*="demo_cost"], #share [class*="demo_verdict"], #share [class*="demo_tool"] h3 span,
    nextjs-portal { display: none !important }`;
  const card = document.createElement("div");
  card.id = "share";
  card.className = home ? "home" : "";
  card.append(brand, title, shown);
  document.head.append(style);
  site.append(card);
  await document.fonts.ready;
  if (home) {
    // The last line stands on the bottom edge of the clip.
    const foot = title.lastElementChild.appendChild(Object.assign(document.createElement("i"), { style: "display: inline-block" }));
    title.style.bottom = `${48 + foot.getBoundingClientRect().bottom - shown.getBoundingClientRect().bottom}px`;
    foot.remove();
  }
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
  for (const path of paths) {
    await send("Page.navigate", { url: site + path });
    await wait(3000);
    const { exceptionDetails } = await send("Runtime.evaluate", { expression: `(${compose})(${path in HOMES})`, awaitPromise: true });
    if (exceptionDetails) throw new Error(`${path}: ${exceptionDetails.exception?.description ?? exceptionDetails.text}`);
    await wait(400);
    const { data } = await send("Page.captureScreenshot", { format: "png" });
    const file = `${HOMES[path] ?? path.split("/").at(-1)}.jpg`;
    const { size } = await sharp(Buffer.from(data, "base64")).jpeg({ quality: 84, mozjpeg: true }).toFile(join(OUT, file));
    console.log(`${file} ${Math.round(size / 1024)} KB`);
  }
  socket.close();
} finally {
  chrome.kill();
  await wait(400);
  rmSync(profile, { recursive: true, force: true, maxRetries: 8, retryDelay: 250 });
}
