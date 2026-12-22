// Puts captures side by side on one sheet, each with its name: `node verif-sheet.mjs out.png width a.png b.png …`.
import { open } from "./cdp.mjs";
import { writeFileSync } from "node:fs";
import { basename } from "node:path";
const [out, width, ...files] = process.argv.slice(2);
const html = `<!doctype html><body style="margin:0;padding:12px;background:#888;font:13px system-ui;display:flex;flex-wrap:wrap;gap:12px;align-items:flex-start">${files
  .map((f) => `<figure style="margin:0;background:#fff;padding:6px"><figcaption style="margin-bottom:4px">${basename(f)}</figcaption><img src="file://${f}" style="display:block;max-width:${Number(width) - 40}px"></figure>`)
  .join("")}</body>`;
const page = out.replace(/\.png$/, ".html");
writeFileSync(page, html);
const p = await open({ width: Number(width), height: 600, dpr: 1, touch: false });
await p.go(`file://${page}`, 600);
await p.shot(out, { full: true });
await p.close();
