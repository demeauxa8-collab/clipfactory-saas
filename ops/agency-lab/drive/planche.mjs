// Renders the before/after board (planche/index.html) to one tall picture.
// BOARD_OUT says where; by default next to the other captures, in the git-ignored out/ folder.
import { fileURLToPath } from "node:url";
import { open, OUT } from "./cdp.mjs";

const page = new URL("./planche/index.html", import.meta.url).href;
const target = process.env.BOARD_OUT ?? `${OUT}planche.png`;
const p = await open({ width: 1600, height: 1000, dpr: 1.5 });
await p.go(page, 900);
console.log(await p.ev("document.documentElement.scrollHeight + ' ' + document.documentElement.scrollWidth + ' images: ' + [...document.images].every(i=>i.naturalWidth>0)"));
await p.shot(target, { full: true });
await p.close();
console.log(fileURLToPath(new URL(`file://${target}`)));
