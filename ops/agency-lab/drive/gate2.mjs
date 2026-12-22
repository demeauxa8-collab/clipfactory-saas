import { open, OUT, WEB } from "./cdp.mjs";
const T = OUT + "gate/"; const W = WEB;
const where = `(()=>{const e=document.activeElement;if(!e||e===document.body)return'(page)';const r=e.getBoundingClientRect();const s=getComputedStyle(e);const a=getComputedStyle(e,'::after');const ring=(s.outlineStyle!=='none'&&parseFloat(s.outlineWidth)>0)||/rgb/.test(s.boxShadow)||/rgb/.test(a.boxShadow);const n=(e.getAttribute('aria-label')||e.innerText||e.value||e.tagName).replace(/\\s+/g,' ').trim().slice(0,46);return n+(ring?'':'  !! pas de contour')+(r.width&&r.height&&r.bottom>0&&r.top<innerHeight?'':'  !! hors écran')})()`;
const status = `[...document.querySelectorAll('[role=status]')].map(e=>e.innerText.replace(/\\s+/g,' ').trim()).filter(Boolean).join(' / ')`;
{ // tout au clavier, de la liste à l'envoi
  const p = await open({ dpr: 1 }); await p.go(W + "/lab/agency?scene=matin&theme=montage", 2200); await p.ev("window.open=()=>null");
  await p.key("ArrowDown"); console.log("↓ :", await p.ev(where)); await p.key("ArrowDown"); console.log("↓ :", await p.ev(where)); await p.key("ArrowDown"); console.log("↓ :", await p.ev(where));
  await p.key("Enter", {}, 700); console.log("RELANCE focus:", await p.ev(where)); await p.key("Enter", {}, 700); console.log("  étape 2, focus:", await p.ev(where)); await p.shot(T + "relance-2.png");
  await p.key("Enter", {}, 900); console.log("  confirmé, focus:", await p.ev(where), "|", await p.ev(status)); await p.shot(T + "relance-fin.png");
  await p.click("css:aside button", 600); console.log("LANCER focus:", await p.ev(where)); await p.paste("https://www.youtube.com/watch?v=marcel"); await p.sleep(1500); console.log("  question, focus:", await p.ev(where)); await p.key("Enter", {}, 600); console.log("  choisi, focus:", await p.ev(where)); await p.key("Enter", {}, 900); console.log("  lancé, focus:", await p.ev(where), "|", await p.ev(status));
  console.log(p.errors); await p.close();
}
{ // tri au clavier jusqu'au bout, puis envoi au clavier
  const p = await open({ dpr: 1 }); await p.go(W + "/lab/agency?scene=matin&theme=montage", 1200); await p.go(W + "/lab/agency/triage/arriere-boutique", 1500); await p.ev("window.open=()=>null");
  // G keeps, E sets aside (the arrows now seek inside the video).
  for (let i = 0; i < 12; i++) await p.key(i % 5 === 3 ? "e" : "g", {}, 140);
  await p.sleep(700); console.log("BILAN focus:", await p.ev(where)); await p.key("Enter", {}, 700); console.log("  étape 2:", await p.ev(where)); await p.key("Enter", {}, 1000); console.log("  fini:", await p.ev(where), "|", await p.ev("document.querySelector('main h1')?.innerText")); await p.shot(T + "fini-clavier.png"); await p.key("Enter", {}, 900); console.log("  Entrée encore:", await p.ev("location.pathname + ' | ' + document.querySelector('main h1')?.innerText"));
  console.log(p.errors); await p.close();
}
{ // client au clavier
  const p = await open({ width: 1366, height: 768, dpr: 1 }); await p.go(W + "/lab/agency?scene=matin&theme=montage", 1200); await p.go(W + "/lab/review/vandenbro", 1600); console.log("CLIENT focus:", await p.ev(where));
  const seen = []; for (let i = 0; i < 5; i++) { await p.key("Tab", {}, 40); seen.push(await p.ev(where)); } console.log("  tab: " + seen.join(" · "));
  await p.click("Voir les clips", 1500); console.log("  clip 1 focus:", await p.ev(where)); const s2 = []; for (let i = 0; i < 11; i++) { await p.key("Tab", {}, 40); s2.push(await p.ev(where)); } console.log("  tab: " + s2.join(" · "));
  await p.click("À retoucher", 600); console.log("  retouche focus:", await p.ev(where)); const s3 = []; for (let i = 0; i < 9; i++) { await p.key("Tab", {}, 40); s3.push(await p.ev(where)); } console.log("  tab: " + s3.join(" · "));
  await p.key("Escape", {}, 500); console.log("  échap:", await p.ev(where));
  console.log(p.errors); await p.close();
}
