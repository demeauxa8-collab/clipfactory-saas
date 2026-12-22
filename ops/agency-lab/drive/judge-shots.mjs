// Every picture of the "judge ten clips" board, each reached by real keys and fingers.
// node judge-shots.mjs [name…]   JUDGE_OUT=/where/to/put/them   JUDGE_THEME=petrole   JUDGE_LANG=fr
import { mkdirSync } from "node:fs";
import { open, OUT, WEB } from "./cdp.mjs";

const out = (process.env.JUDGE_OUT ?? OUT + "judge").replace(/\/?$/, "/");
const theme = process.env.JUDGE_THEME ?? "petrole";
const lang = process.env.JUDGE_LANG === "en" ? "&lang=en" : "";
const word = (fr, en) => (lang ? en : fr);
mkdirSync(out, { recursive: true });

const keys = (list) => async (page) => {
  for (const key of list.split(" ")) await page.key(key, {}, 360);
  await page.sleep(500);
};
const go = (page, path) => page.go(`${WEB}/lab/judge/${path}${path.includes("?") ? "&" : "?"}theme=${theme}${lang}`, 1700);

/** Four kept, two refused from the weak end, and the seventh being given another start. */
const midway = (next, back) =>
  keys(`g g g g ${Array(5).fill(next).join(" ")} 1 ${Array(4).fill(next).join(" ")} 7 ${next} ${next} d`);

/** A finger, halfway through its gesture. */
const drag = (dx, dy, x, y) => async (page) => {
  const touch = (type, points) => page.send("Input.dispatchTouchEvent", { type, touchPoints: points });
  await touch("touchStart", [{ x, y }]);
  for (let i = 1; i <= 14; i++) {
    await touch("touchMove", [{ x: x + (dx * i) / 14, y: y + (dy * i) / 14 }]);
    await page.sleep(16);
  }
  await page.sleep(300);
};
const lift = async (page) => {
  await page.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  await page.sleep(500);
};
const blur = (page) => page.ev("document.activeElement?.blur()");

/** Both changes made: one second more at the end of the first, one word retyped in the second. */
const fixed = async (page) => {
  await page.ev(`document.querySelector('[role=slider][aria-label="${word("Fin du clip", "End of the clip")}"]').focus()`);
  await page.key("ArrowRight", { mods: 8 }, 200); // Shift: a whole second
  await blur(page);
  await page.key("g", {}, 500);
  await page.ev("(()=>{const i=document.querySelector('main input:not([type=file])');i.focus();i.select()})()");
  const line = await page.ev("document.activeElement.value");
  await page.type(line.replace("onze", "un"));
  await blur(page);
  await page.key("g", {}, 400);
  await page.key("ArrowUp", {}, 900);
};
const fixedInText = async (page) => {
  await page.click(word("silence", "silence"), 300);
  await blur(page);
  await page.key("g", {}, 500);
  await page.click("Quatre-vingt-onze", 300);
  await page.ev("document.activeElement.select()");
  await page.type("Quatre-vingt-un");
  await page.key("Enter", {}, 300);
  await blur(page);
  await page.key("g", {}, 400);
  await page.key("ArrowUp", {}, 900);
};

const WIDE = [1440, 900];
const PHONE = [390, 844];
/** name → size, address, what is done before the picture, the second every film holds. */
const SHOTS = {
  "fil-1440-debut": [WIDE, "feed", null, 1.4],
  "fil-1440-autre-debut": [WIDE, "feed", keys("g g g g g g ArrowRight"), 1.1],
  "fil-1440-retouche": [WIDE, "feed?scene=back", fixed, 24.4],
  "fil-390-debut": [PHONE, "feed", null, 1.4],
  "fil-390-geste": [PHONE, "feed", drag(0, -330, 195, 470), 1.4],
  "mur-1440-debut": [WIDE, "wall", null, 0.9],
  "mur-1440-autre-debut": [WIDE, "wall", midway("ArrowRight"), 1.1],
  "mur-1440-retouche": [WIDE, "wall?scene=back", fixed, 24.4],
  "mur-390-debut": [PHONE, "wall", null, 0.9],
  "mur-390-geste": [
    PHONE,
    "wall",
    async (page) => {
      await keys("g g g g ArrowRight ArrowRight")(page);
      await drag(0, 210, 195, 250)(page);
      await lift(page);
    },
    0.9,
  ],
  "phrases-1440-debut": [WIDE, "lines", null, 0.9],
  "phrases-1440-autre-debut": [WIDE, "lines", midway("ArrowDown"), 1.1],
  "phrases-1440-retouche": [WIDE, "lines?scene=back", fixedInText, 24.4],
  "phrases-390-debut": [PHONE, "lines", null, 0.9],
  "phrases-390-geste": [PHONE, "lines", drag(-118, 0, 330, 100), 0.9],
  "pouce-1440-resultat": [WIDE, "wall?scene=thumb", (page) => page.sleep(700), 0.9],
  "pouce-390-test": [PHONE, "feed?scene=thumb", keys("ArrowDown"), 1.4],
  "contact-1440": [WIDE, "wall?contact=none", keys("g g g"), 0.9],
  "contact-390": [PHONE, "wall?contact=none", keys("g g g"), 0.9],
};

/** Nothing is photographed before every film on screen shows its own picture. */
const settled = async (page) => {
  for (let i = 0; i < 60; i++) {
    const waiting = await page.ev(`[...document.querySelectorAll('video')].filter(v=>{
      const r=v.getBoundingClientRect();
      return r.width>0&&r.bottom>0&&r.top<innerHeight&&getComputedStyle(v).opacity!=='0'&&(v.readyState<2||v.seeking)
    }).length`);
    if (!waiting) break;
    await page.sleep(150);
  }
  await page.sleep(250);
};

const wanted = process.argv.slice(2);
let faults = 0;
for (const [name, [[width, height], path, before, freeze]] of Object.entries(SHOTS)) {
  if (wanted.length && !wanted.some((part) => name.includes(part))) continue;
  // Above 1.5 the headless camera freezes on ten films at once.
  const page = await open({ width, height, dpr: width < 768 ? 2 : 1.5 });
  await go(page, path);
  await settled(page);
  await before?.(page);
  await settled(page);
  // A page where nothing moves gives the headless camera no frame to take: one pixel keeps ticking.
  await page.ev(`(()=>{const s=document.createElement('style');s.textContent='@keyframes tick{50%{opacity:.02}}body::after{content:"";position:fixed;right:0;bottom:0;width:1px;height:1px;opacity:.01;animation:tick .2s infinite;background:currentColor}';document.head.append(s)})()`);
  await page.ev(`window.dispatchEvent(new CustomEvent("judge:freeze",{detail:${freeze}}))`);
  await page.sleep(250);
  await settled(page);
  await page.shot(`${out}${name}.png`);
  const wide = await page.ev("document.documentElement.scrollWidth - innerWidth");
  if (wide > 0 || page.errors.length) {
    faults++;
    console.log(name, wide > 0 ? `overflows by ${wide}` : "", page.errors.slice(0, 2).join(" | "));
  }
  await page.close();
  console.log(name);
}
console.log(`done, ${faults} fault(s), ${out}`);
