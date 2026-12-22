// One look at a "judge ten clips" screen: node judge-look.mjs wall?theme=petrole out.png [width] [height] [key,key…] [freeze seconds]
import { open, OUT, WEB } from "./cdp.mjs";
const [path, file, width = "1440", height = "900", keys = "", freeze = "1.3"] = process.argv.slice(2);
const page = await open({ width: +width, height: +height, dpr: +width < 768 ? 2 : 1.5 });
await page.go(`${WEB}/lab/judge/${path}`, 1600);
for (const key of keys.split(",").filter(Boolean)) {
  if (key.startsWith("wait")) await page.sleep(+key.slice(4));
  else if (key.startsWith("click:")) await page.click(key.slice(6));
  else await page.key(key, {}, 420);
}
await page.ev(`window.dispatchEvent(new CustomEvent("judge:freeze",{detail:${freeze}}))`);
await page.sleep(500);
await page.shot(file.startsWith("/") ? file : OUT + file);
const wide = await page.ev("document.documentElement.scrollWidth - innerWidth");
if (wide > 0) console.log("overflow", wide);
if (page.errors.length) console.log(page.errors.slice(0, 4).join("\n"));
await page.close();
