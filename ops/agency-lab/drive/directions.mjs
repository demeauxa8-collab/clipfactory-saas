// Captures of the three ways to sort (?d=a|b|c), desktop and phone, with the same decisions.
import { open, OUT, WEB } from "./cdp.mjs";
const O = (process.env.DIR_OUT ?? OUT + "directions/").replace(/\/?$/, "/");
const theme = process.env.THEME ?? "montage";
const only = process.argv[2];
const url = (d) => `${WEB}/lab/agency/triage/arriere-boutique?d=${d}`;
const reset = async (p) => p.go(`${WEB}/lab/agency?scene=matin&theme=${theme}`, 1500);
const hover = async (p, sel) => { const b = await p.box(sel); if (b) await p.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: b.x, y: b.y }); await p.sleep(700); };

async function desktop(d) {
  const p = await open({ dpr: 1 });
  await reset(p); await p.go(url(d), 2200);
  if (d === "a") {
    await p.key("g", {}, 900); await p.key("e", {}, 500); await p.key("3", {}, 900);
    await p.sleep(1200); await p.shot(O + `a-1440-${theme}.png`);
    await p.key("e", {}, 700); await p.shot(O + `a-1440-raison-${theme}.png`);
    await p.key("Escape", {}, 400); await p.click("idées testées", 500); await p.shot(O + `a-1440-fiche-${theme}.png`);
  }
  if (d === "b") {
    await p.shot(O + `b-1440-0-${theme}.png`);
    await p.key("ArrowRight", {}, 300); await p.key("g", {}, 300); await p.key("ArrowRight", {}, 300); await p.key("ArrowRight", {}, 300); await p.key("e", {}, 400); await p.key("3", {}, 400);
    await p.key("ArrowRight", {}, 300); await p.key("g", {}, 300); await p.key("ArrowRight", {}, 300); await p.key("ArrowRight", {}, 300); await p.key("e", {}, 400); await p.key("1", {}, 400);
    await p.key("ArrowLeft", {}, 300);
    await p.sleep(1500); await p.shot(O + `b-1440-${theme}.png`);
    await p.key("e", {}, 700); await p.shot(O + `b-1440-raison-${theme}.png`);
    await p.key("Escape", {}, 300);
  }
  if (d === "c") {
    await p.key("g", {}, 500); await p.key("e", {}, 400); await p.key("3", {}, 500); await p.key("g", {}, 500); await p.key("ArrowDown", {}, 300);
    await p.sleep(1500); await p.shot(O + `c-1440-${theme}.png`);
    await p.key("e", {}, 700); await p.shot(O + `c-1440-raison-${theme}.png`);
  }
  console.log(d, "1440", p.errors); await p.close();
}
async function phone(d) {
  const m = await open({ width: 390, height: 844, dpr: 2, touch: true });
  await reset(m); await m.go(url(d), 2200);
  if (d === "a") {
    await m.click("Garder", 900); await m.sleep(900); await m.shot(O + `a-390-${theme}.png`);
    await m.click("Écarter", 800); await m.shot(O + `a-390-raison-${theme}.png`);
  }
  if (d === "b") {
    await m.click("css:[data-tile]", 1200); await m.shot(O + `b-390-${theme}.png`);
    await m.click("Écarter", 800); await m.shot(O + `b-390-raison-${theme}.png`);
  }
  if (d === "c") {
    await m.shot(O + `c-390-${theme}.png`);
    await m.click("css:[data-row] button", 1500); await m.shot(O + `c-390-clip-${theme}.png`);
  }
  console.log(d, "390", m.errors); await m.close();
}
for (const d of ["a", "b", "c"]) { if (only && only !== d) continue; await desktop(d); await phone(d); }
