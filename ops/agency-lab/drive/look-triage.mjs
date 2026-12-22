// Captures of the triage screen as it stands, desktop and phone.
import { open, OUT, WEB } from "./cdp.mjs";
const O = OUT + "now/";
const theme = process.argv[2] ?? "montage";
{
  const p = await open({ dpr: 1 });
  await p.go(`${WEB}/lab/agency?scene=matin&theme=${theme}`, 2200);
  await p.shot(O + `accueil-${theme}.png`);
  await p.go(`${WEB}/lab/agency/triage/arriere-boutique`, 2200);
  await p.shot(O + `tri-1-${theme}.png`);
  await p.click("Garder", 1200); await p.click("Écarter", 1200);
  await p.shot(O + `tri-3-${theme}.png`);
  console.log(p.errors); await p.close();
}
{
  const m = await open({ width: 390, height: 844, dpr: 2, touch: true });
  await m.go(`${WEB}/lab/agency?scene=matin&theme=${theme}`, 1500);
  await m.go(`${WEB}/lab/agency/triage/arriere-boutique`, 2200);
  await m.shot(O + `m-tri-1-${theme}.png`);
  console.log(m.errors); await m.close();
}
