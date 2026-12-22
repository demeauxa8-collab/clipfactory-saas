// A finger halfway through a gesture: node judge-drag.mjs feed out.png dx dy [startX startY] [freeze]
import { open, OUT, WEB } from "./cdp.mjs";
const [path, file, dx, dy, sx = "195", sy = "470", freeze = "1.4", before = ""] = process.argv.slice(2);
const page = await open({ width: 390, height: 844, dpr: 2 });
await page.go(`${WEB}/lab/judge/${path}`, 1500);
for (const find of before.split(",").filter(Boolean)) await page.click(find, 500);
await page.ev(`window.dispatchEvent(new CustomEvent("judge:freeze",{detail:${freeze}}))`);
await page.sleep(400);
const at = (x, y) => [{ x, y }];
await page.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: at(+sx, +sy) });
for (let i = 1; i <= 14; i++) {
  await page.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: at(+sx + (dx * i) / 14, +sy + (dy * i) / 14) });
  await page.sleep(16);
}
await page.sleep(350);
await page.shot(file.startsWith("/") ? file : OUT + file);
await page.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
await page.sleep(700);
if (page.errors.length) console.log(page.errors.slice(0, 4).join("\n"));
await page.close();
