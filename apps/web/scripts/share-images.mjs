// The picture people see when a page is shared: its title over its own demonstration.
//
//   npm run dev -- --port 3100          (in another terminal)
//   node scripts/share-images.mjs http://localhost:3100 /clipping-ia /guides/clipper-un-podcast
//
// Writes public/media/share/<name>.jpg, 1200 × 630. Needs Google Chrome. Prices are
// left out: a picture already shared cannot be corrected.

import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as wait } from "node:timers/promises";

import sharp from "sharp";

const [site, ...paths] = process.argv.slice(2);
const OUT = new URL("../public/media/share/", import.meta.url).pathname;
const CHROME = process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

/** Runs in the page: keeps the mark, the title and the demonstration, set in the font every machine gets. */
async function compose() {
  const main = document.querySelector("main");
  const mark = document.querySelector("header span[aria-hidden]").cloneNode(true);
  const title = main.querySelector("h1").cloneNode(true);
  const demo = main.querySelector('[class*="stage_stage"]') ?? main.querySelector("section");
  const style = document.createElement("style");
  style.textContent = `
    html, body { overflow: hidden !important }
    #share { position: fixed; inset: 0; z-index: 9999; display: flex; flex-direction: column; gap: 30px;
      padding: 44px 56px 0; background: #08090a; font-family: var(--font-inter) }
    #share, #share * { animation: none !important; transition: none !important }
    #share > p { display: flex; align-items: center; gap: 20px; margin: 0; color: #f6f6f8;
      font: 600 24px/1 var(--font-inter); letter-spacing: -0.02em }
    #share > p > span { transform: scale(1.35); transform-origin: left center }
    #share > h1 { max-width: 1088px; margin: 0; font: 600 72px/0.98 var(--font-inter); letter-spacing: -0.055em }
    #share > h1 * { font: inherit; letter-spacing: inherit }
    #share > :last-child { flex: none; width: 1088px; max-width: none; margin: 0; font-family: var(--font-inter) }
    #share header, #share [class*="demo_cost"], #share [class*="demo_verdict"], #share [class*="demo_tool"] h3 span,
    nextjs-portal { display: none !important }`;
  const brand = document.createElement("p");
  brand.append(mark, "ClipFactory");
  const card = document.createElement("div");
  card.id = "share";
  card.append(brand, title, demo);
  document.head.append(style);
  main.parentElement.append(card);
  await document.fonts.ready;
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
    const { exceptionDetails } = await send("Runtime.evaluate", { expression: `(${compose})()`, awaitPromise: true });
    if (exceptionDetails) throw new Error(`${path}: ${exceptionDetails.exception?.description ?? exceptionDetails.text}`);
    await wait(400);
    const { data } = await send("Page.captureScreenshot", { format: "png" });
    const file = `${path.split("/").at(-1)}.jpg`;
    const { size } = await sharp(Buffer.from(data, "base64")).jpeg({ quality: 84, mozjpeg: true }).toFile(join(OUT, file));
    console.log(`${file} ${Math.round(size / 1024)} KB`);
  }
  socket.close();
} finally {
  chrome.kill();
  await wait(400);
  rmSync(profile, { recursive: true, force: true, maxRetries: 8, retryDelay: 250 });
}
