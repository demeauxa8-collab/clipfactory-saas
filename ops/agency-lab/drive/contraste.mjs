// Contrast of every visible text against its real ground, in the four themes, on every screen
// of the four journeys; then what is not text but carries information: placeholders, field
// borders, the marks of the sort, the key hints, and the focus ring of every control Tab reaches.
// `node contraste.mjs` prints the failures; any argument prints every screen. AGENCY_WIDTH=390 for the phone.
import { open, OUT, WEB as W } from "./cdp.mjs";
import { mkdirSync, writeFileSync } from "node:fs";
import { helpers, ring } from "./measure.mjs";
const verbose = Boolean(process.argv[2]);
const WIDTH = Number(process.env.AGENCY_WIDTH ?? 1440);
const PHONE = WIDTH < 768;
const THEMES = (process.env.AGENCY_THEMES ?? "montage,encre,bleu,petrole").split(",");

// Text: 4.5:1, 3:1 from 24 px or 18.66 px bold.
const audit = `(()=>{${helpers}
const w=document.createTreeWalker(top,NodeFilter.SHOW_TEXT);const low=[];let n=0,min=99,minT='';
while(w.nextNode()){const t=w.currentNode,e=t.parentElement;if(!t.data.trim()||/^(SCRIPT|STYLE|NOSCRIPT|TITLE|VIDEO)$/.test(e.tagName)||e.closest('nextjs-portal,[data-player]')||!vis(e))continue;const r=document.createRange();r.selectNodeContents(t);const b=r.getBoundingClientRect();if(b.width<2)continue;
let op=1;for(let k=e;k;k=k.parentElement)op*=+getComputedStyle(k).opacity;const s=getComputedStyle(e);const g=ground(e);let c=rgba(s.color);c=[c[0],c[1],c[2],c[3]*op];const ink=over(c,g);const v=ratio(ink,g);n++;const big=parseFloat(s.fontSize)>=24||(parseFloat(s.fontSize)>=18.66&&+s.fontWeight>=700);if(v<min){min=v;minT=t.data.trim().slice(0,40)}if(v<(big?3:4.5))low.push(v.toFixed(2)+' '+s.fontSize+' '+hex(ink)+' sur '+hex(g)+' « '+t.data.trim().slice(0,50)+' »')}
return{n,min:+min.toFixed(2),minT,low}})()`;

// What is not text: each entry is [kind, what, ink, ground, ratio, needed].
const shapes = `(()=>{${helpers}
const out=[];const push=(kind,what,ink,g,need)=>out.push([kind,what,hex(ink),hex(g),+ratio(ink,g).toFixed(2),need]);
for(const e of top.querySelectorAll('input,textarea')){if(!vis(e)||!e.placeholder||e.value)continue;const g=ground(e);push('texte indicatif',e.placeholder.slice(0,40),over(rgba(getComputedStyle(e,'::placeholder').color),g),g,4.5)}
for(const e of top.querySelectorAll('input:not([type=range]):not([type=hidden]),textarea,.border-input')){if(!vis(e))continue;const s=getComputedStyle(e);if(!(parseFloat(s.borderTopWidth)>0)||s.borderTopStyle==='none')continue;const g=ground(e.parentElement);push('bord de champ',name(e),over(rgba(s.borderTopColor),g),g,3)}
for(const bar of top.querySelectorAll('[role=progressbar]')){if(!vis(bar))continue;const g=ground(bar);for(const m of bar.querySelectorAll('span')){const s=getComputedStyle(m);const b=rgba(s.backgroundColor);if(!b[3]||!vis(m))continue;const c=m.className;const kind=/bg-primary/.test(c)?'clip en cours':/h-0\\.5/.test(c)?'écarté':/bg-tick/.test(c)?'à trier':'décidé';push('repère du tri',kind,over(b,ground(m.parentElement)),kind==='décidé'&&m.parentElement!==bar?ground(m.parentElement):g,3)}}
for(const k of top.querySelectorAll('kbd')){if(!vis(k))continue;const s=getComputedStyle(k);const g=ground(k);push('touche (contour)',k.innerText,over(rgba(s.borderTopColor),g),g,3)}
return out})()`;

const report = { width: WIDTH, themes: {} };
let all = 0, worst = 99;
for (const theme of THEMES) {
  const p = await open({ width: WIDTH, height: PHONE ? 844 : 900, dpr: 1, touch: PHONE });
  const T = (report.themes[theme] = { texts: 0, min: 99, minText: "", failures: [], shapes: [], rings: [], screens: 0 });
  const say = async (screen) => {
    const r = await p.ev(audit);
    T.texts += r.n; T.screens++; all += r.n;
    if (r.min < T.min) { T.min = r.min; T.minText = `${screen}: ${r.minT}`; }
    worst = Math.min(worst, r.min);
    for (const low of r.low) T.failures.push(`${screen}: ${low}`);
    for (const s of await p.ev(shapes)) T.shapes.push([screen, ...s]);
    if (r.low.length || verbose) console.log(theme, screen, r.n, "min", r.min, r.minT, r.low);
  };
  /** Tab through the screen once, and measure the ring of each control reached. */
  const rings = async (screen, most = 40) => {
    const seen = new Set();
    for (let i = 0; i < most; i++) {
      await p.key("Tab", {}, 60);
      const f = await p.ev(ring);
      const key = f.name + f.tag;
      if (f.name === "(page)") continue;
      if (seen.has(key)) break;
      seen.add(key);
      T.rings.push([screen, f.name, f.how || "AUCUN", f.ratio, f.ink, f.around, f.onScreen]);
    }
  };
  const dialog = () => p.ev("Boolean(document.querySelector('[role=dialog]'))");
  /** Escape, then wait for the dialog to be gone: a click during its exit lands on the overlay. */
  const esc = async () => { await p.key("Escape", {}, 300); for (let i = 0; i < 20 && (await dialog()); i++) await p.sleep(100); };
  const launch = async () => { await p.click("Clipper une vidéo", 700); if (!(await dialog())) throw new Error("the launch dialog did not open"); };

  await p.go(`${W}/lab/agency?scene=matin&theme=${theme}`, 2200); await say("accueil"); await rings("accueil");
  // The theme menu lives in the rail: in the drawer on a phone.
  if (PHONE) { await p.click("Ouvrir le menu", 700); await say("menu"); await rings("menu", 16); }
  await p.click("Ambiance", 600); await say("thème"); await esc();
  if (PHONE) await esc();
  // The launch dialog: empty, error (Enter in the empty field: no submit button before a link), new client, known client, private video.
  await launch(); await say("lancer vide"); await rings("lancer vide", 8);
  await p.click("css:[role=dialog] input", 100); await p.key("Enter", {}, 400); await say("lancer erreur");
  await p.paste("https://www.youtube.com/watch?v=marcel"); await p.sleep(1500); await say("pour qui"); await rings("pour qui", 12);
  await p.click("Nouveau client : Chauffe Marcel", 400); await say("nouveau"); await rings("nouveau", 12); await esc();
  await launch(); await p.paste("https://www.youtube.com/watch?v=ab35"); await p.sleep(1500); await say("client connu"); await esc();
  await launch(); await p.paste("https://www.youtube.com/watch?v=prive1"); await p.sleep(1500); await say("vidéo privée"); await esc();
  // Reminder, both steps.
  await p.ev("window.open=()=>null"); await p.click("Préparer la relance", 700); await say("relancer"); await rings("relancer", 10);
  await p.click("Ouvrir WhatsApp", 600); await say("relancer 2"); await rings("relancer 2", 6); await esc();
  // The private video: "Écrire à Nolwa" (was "Débloquer").
  await p.click("Écrire à Nolwa", 700); await say("vidéo bloquée"); await esc();
  // Triage: first clip, after a keep, the pause, then to the end.
  await p.click("Trier", 1500); await say("tri 1"); await rings("tri 1", 14);
  await p.click("Garder", 900); await say("tri 2"); await p.click("Écarter", 900); await say("tri 3");
  await p.click("Finir plus tard", 900); await say("pause");
  await p.click("Continuer le tri", 1200);
  // Until the summary: a tap that lands during the change of clip is not counted.
  for (let i = 0; i < 24 && (await p.ev("Boolean(document.querySelector('[data-stage]'))")); i++) await p.click(i % 4 === 1 ? "Écarter" : "Garder", 400);
  await p.sleep(700); await say("bilan"); await rings("bilan", 30);
  await p.click("css:ul[aria-label] li button", 900); await say("bilan, un clip"); await esc();
  await p.ev("window.open=()=>null"); await p.click("Ouvrir WhatsApp", 700); await say("envoi 2"); await rings("envoi 2", 6);
  await p.click("J’ai envoyé le message", 900); await say("ensuite"); await rings("ensuite", 30);
  await p.go(`${W}/lab/agency/campaigns`, 900); await say("campagnes");
  await p.go(`${W}/lab/agency/campaigns/vandenbro`, 900); await say("campagne");
  await p.go(`${W}/lab/agency/campaigns/budget-sans-tabou`, 900); await say("retouches"); await rings("retouches", 40);
  await p.click("Regarder vers 0:12", 900); await say("retouche, le clip"); await esc();
  await p.click("Télécharger les 2 clips", 2000); await say("téléchargé");
  await p.ev("window.open=()=>null"); await p.click("Préparer l’envoi", 900); await say("renvoi");
  await p.click("Ouvrir WhatsApp", 600); await say("renvoi 2"); await p.click("J’ai envoyé le message", 900); await say("renvoyé");
  for (const s of ["vide", "premier", "un", "erreur", "grosse", "charge"]) { await p.go(`${W}/lab/agency?scene=${s}`, 1200); await say(s); }
  await p.go(`${W}/lab/agency/triage/arriere-boutique`, 1500); await say("tri, 75 clips");
  // The client's page.
  await p.go(`${W}/lab/agency?scene=matin`, 700); await p.go(`${W}/lab/review/vandenbro`, 1200); await say("client accueil"); await rings("client accueil", 6);
  await p.click("Voir les clips", 900); await say("client clip"); await rings("client clip", 12);
  await p.click("À retoucher", 500); await say("client retouche"); await rings("client retouche", 12);
  await p.click("Envoyer la demande", 300); await say("client erreur"); await p.click("La fin est coupée", 200); await say("client raison");
  await p.click("Envoyer la demande", 900); await say("client clip 2"); await p.click("Refuser", 900);
  for (let i = 0; i < 4; i++) await p.click("C’est bon", 400);
  await p.sleep(500); await say("client fin"); await rings("client fin", 12);
  await p.click("Changer", 900); await say("client changer");
  await p.go(`${W}/lab/agency?scene=matin`, 700); await p.go(`${W}/lab/review/vandenbro?panne=1`, 1200); await p.click("Voir les clips", 900); await p.click("C’est bon", 900); await say("client panne");
  await p.go(`${W}/lab/review/vandenbro?expire=1`, 1200); await say("client expiré");
  await p.go(`${W}/lab/review/vandenbro?apercu=1`, 1200); await say("client aperçu");
  if (p.errors.length) console.log(theme, "erreurs de la page", p.errors);
  await p.close();
}

mkdirSync(OUT + "verif/", { recursive: true });
writeFileSync(OUT + `verif/contraste-${WIDTH}.json`, JSON.stringify(report, null, 1));
for (const [theme, T] of Object.entries(report.themes)) {
  const bad = T.shapes.filter((s) => s[5] < s[6]);
  const weak = T.rings.filter((r) => r[3] < 3 || r[2] === "AUCUN" || !r[6]);
  const minOf = (kind) => Math.min(...T.shapes.filter((s) => s[1] === kind).map((s) => s[5]));
  console.log(`\n${theme} (${WIDTH} px): ${T.screens} écrans, ${T.texts} textes, minimum ${T.min} (${T.minText}), ${T.failures.length} textes sous le seuil`);
  for (const f of T.failures) console.log("  TEXTE", f);
  console.log(`  hors texte : indicatif ${minOf("texte indicatif")}, bords de champ ${minOf("bord de champ")}, repères du tri ${minOf("repère du tri")}, touches ${minOf("touche (contour)")} ; anneaux mesurés ${T.rings.length}, minimum ${Math.min(...T.rings.map((r) => r[3]))}`);
  const once = new Map(); for (const s of bad) once.set(s.slice(1, 5).join(" "), s);
  for (const s of once.values()) console.log("  FORME", s.join(" | "));
  for (const r of weak) console.log("  ANNEAU", r.join(" | "));
}
console.log("\ntextes mesurés", all, "contraste minimum", worst);
