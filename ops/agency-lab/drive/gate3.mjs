// Gate 3: the whole product with the keyboard only. No click: every step is a key.
// At each step: what has the focus (as Chrome's accessibility tree names it), whether a ring
// is drawn and its contrast, whether the focus is on the page itself or off screen, and what
// the live regions said since the step before. A crop around the focus is saved for each step.
// `node gate3.mjs [theme]` (encre by default); `node gate3.mjs encre reduced` for the reduced-motion check only.
import { open, OUT, WEB as W } from "./cdp.mjs";
import { mkdirSync, writeFileSync } from "node:fs";
import { liveLog, ring } from "./measure.mjs";
const theme = process.argv[2] ?? "encre";
const O = `${OUT}verif/gate3-${theme}/`;
mkdirSync(O, { recursive: true });
const rows = [];
let n = 0;

async function session(size) {
  const p = await open({ dpr: 1, ...size });
  await p.send("Page.addScriptToEvaluateOnNewDocument", { source: liveLog });
  await p.send("Page.addScriptToEvaluateOnNewDocument", { source: "window.open=()=>null" });
  await p.send("Accessibility.enable");
  await p.send("Browser.grantPermissions", { permissions: ["clipboardReadWrite", "clipboardSanitizedWrite"], origin: W });
  await p.send("Emulation.setFocusEmulationEnabled", { enabled: true });

  /** What a screen reader gets for the focused element: role, name, state, description. */
  const ax = async () => {
    const r = await p.send("Runtime.evaluate", { expression: "document.activeElement" });
    const objectId = r.result?.result?.objectId;
    if (!objectId) return {};
    const t = await p.send("Accessibility.getPartialAXTree", { objectId, fetchRelatives: false });
    const node = t.result?.nodes?.find((one) => !one.ignored) ?? t.result?.nodes?.[0];
    if (!node) return {};
    const props = Object.fromEntries((node.properties ?? []).map((one) => [one.name, one.value?.value]));
    const state = ["pressed", "checked", "expanded", "invalid", "busy", "keyshortcuts", "valuetext"]
      .filter((key) => props[key] !== undefined && props[key] !== false && props[key] !== "false")
      .map((key) => `${key}=${props[key]}`);
    return { role: node.role?.value, name: node.name?.value ?? "", description: node.description?.value ?? "", state: state.join(" ") };
  };
  const dialogName = () =>
    p.ev(`(()=>{const d=[...document.querySelectorAll('[role=dialog]')].pop();if(!d)return'';const id=d.getAttribute('aria-labelledby');return(id&&document.getElementById(id)?.innerText)||d.getAttribute('aria-label')||'(dialogue sans nom)'})()`);
  const progress = () => p.ev(`[...document.querySelectorAll('[role=progressbar]')].filter(e=>e.getBoundingClientRect().width>0).map(e=>e.getAttribute('aria-valuetext')).join(' / ')`);

  /** Records the step: focus, ring, announcements, a crop. */
  const rec = async (step, note = "") => {
    n++;
    const f = await p.ev(ring);
    const a = await ax();
    const said = await p.ev("window.__said ? window.__said.splice(0) : []");
    const dialog = await dialogName();
    const bar = await progress();
    const file = `${O}${String(n).padStart(2, "0")}.png`;
    if (f.rect && f.onScreen) {
      const [x, y, w, h] = f.rect;
      const pad = 28;
      const [sx, sy] = await p.ev("[scrollX, scrollY]");
      const clip = { x: Math.max(0, x - pad) + sx, y: Math.max(0, y - pad) + sy, width: Math.min(w + pad * 2, p.width), height: Math.min(h + pad * 2, p.height) };
      await p.shot(file, { clip });
    } else await p.shot(file);
    const row = {
      n, step, focus: f.name === "(page)" ? "(page : body)" : `${a.role ?? f.tag} « ${a.name || f.name} »`,
      state: a.state || "", description: a.description || "", ring: f.name === "(page)" ? "—" : f.how ? `${f.how} ${f.ratio}:1` : "AUCUN",
      onScreen: f.name === "(page)" ? "—" : f.onScreen ? "oui" : "NON", dialog, said, progress: bar, note, file: file.replace(OUT, ""),
    };
    rows.push(row);
    console.log(`${row.n}. ${step} → ${row.focus} ${row.state} | anneau ${row.ring} | à l’écran ${row.onScreen}${dialog ? ` | dialogue « ${dialog} »` : ""}${bar ? ` | barre « ${bar} »` : ""}${said.length ? `\n     annoncé : ${said.join(" ⏐ ")}` : ""}${note ? `\n     note : ${note}` : ""}`);
    return row;
  };
  const tab = async (count = 1, shift = false) => { for (let i = 0; i < count; i++) await p.key("Tab", { mods: shift ? 8 : 0 }, 80); };
  const name = () => p.ev("(()=>{const e=document.activeElement;if(!e||e===document.body)return'';return(e.getAttribute('aria-label')||e.innerText||e.value||'').replace(/\\s+/g,' ').trim()})()");
  /** Tab until the focus is on `label`; returns the names passed on the way. */
  const tabTo = async (label, most = 60, shift = false) => {
    const passed = [];
    for (let i = 0; i < most; i++) {
      await tab(1, shift);
      const now = await name();
      passed.push(now || "(page)");
      if (now.includes(label)) return passed;
    }
    throw new Error(`Tab never reached « ${label} » after: ${passed.join(" · ")}`);
  };
  const paste = async (text) => {
    await p.ev(`navigator.clipboard.writeText(${JSON.stringify(text)})`);
    await p.send("Input.dispatchKeyEvent", { type: "rawKeyDown", key: "v", code: "KeyV", windowsVirtualKeyCode: 86, modifiers: 4, commands: ["paste"] });
    await p.send("Input.dispatchKeyEvent", { type: "keyUp", key: "v", code: "KeyV", windowsVirtualKeyCode: 86, modifiers: 4 });
  };
  const video = () => p.ev("(()=>{const v=document.querySelector('[data-stage] video');return v?{t:+v.currentTime.toFixed(2),paused:v.paused}:null})()");
  return { p, rec, tab, tabTo, name, paste, video };
}

const reducedOnly = process.argv[3] === "reduced";
if (!reducedOnly) {
  // ── The agency, 1440 × 900 ──────────────────────────────────────────────
  const { p, rec, tab, tabTo, paste, video } = await session({ width: 1440, height: 900 });
  await p.go(`${W}/lab/agency?scene=matin&theme=${theme}`, 2200);
  await rec("accueil chargé");
  // The whole Tab order of the home page, with where each one is.
  const order = [];
  for (let i = 0; i < 40; i++) {
    await tab();
    const f = await p.ev(ring);
    if (order.length && f.name === order[0].name) break;
    order.push(f);
  }
  console.log("ordre de Tab de l’accueil :\n  " + order.map((f) => `${f.name} [${f.rect?.slice(0, 2).join(",")}] ${f.how || "AUCUN"}`).join("\n  "));
  rows.push({ step: "ordre de Tab, accueil", order: order.map((f) => [f.name, f.rect, f.how, f.ratio, f.onScreen]) });
  // Arrows walk the list.
  await p.go(`${W}/lab/agency?scene=matin`, 1800);
  await p.key("ArrowDown"); await rec("↓ depuis la page");
  await p.key("ArrowDown"); await rec("↓");
  await p.key("ArrowDown"); await rec("↓");
  await p.key("ArrowUp"); await rec("↑");
  await p.key("ArrowDown"); await rec("↓ (retour sur la relance)");
  // The reminder.
  await p.key("Enter", {}, 900); await rec("Entrée : relance ouverte");
  await tab(); await rec("Tab dans la relance");
  await tab(1, true); await rec("Maj+Tab");
  await p.key("Enter", {}, 900); await rec("Entrée : WhatsApp ouvert, étape 2");
  await p.key("Enter", {}, 1000); await rec("Entrée : « J’ai envoyé le message »");
  // The status line and its way back: can Tab reach it before it leaves (8 s)?
  const t0 = Date.now();
  try { const passed = await tabTo("Je ne l’ai pas envoyé", 40); await rec(`Tab jusqu’à « Je ne l’ai pas envoyé » (${passed.length} Tab, ${((Date.now() - t0) / 1000).toFixed(1)} s)`); }
  catch (error) { await rec("Tab vers « Je ne l’ai pas envoyé »", String(error.message).slice(0, 200)); }
  // Launch.
  await p.go(`${W}/lab/agency?scene=matin`, 1800);
  const toLaunch = await tabTo("Clipper une vidéo");
  await rec(`Tab jusqu’à « Clipper une vidéo » (${toLaunch.length} Tab)`);
  await p.key("Enter", {}, 900); await rec("Entrée : dialogue ouvert");
  await p.key("Enter", {}, 500); await rec("Entrée dans le champ vide");
  await paste("https://www.youtube.com/watch?v=marcel"); await p.sleep(1700); await rec("Cmd+V d’un lien inconnu");
  await tab(); await rec("Tab dans « C’est pour qui ? »");
  await tab(1, true); await p.key("Enter", {}, 700); await rec("Entrée sur « Nouveau client »");
  await tab(1, true); await rec("Maj+Tab (le nom du client)");
  await tab(); await p.key("Enter", {}, 1000); await rec("Entrée sur « Créer 3 clips »");
  // Typing a link by hand, character by character.
  await p.go(`${W}/lab/agency?scene=matin`, 1800);
  await tabTo("Clipper une vidéo"); await p.key("Enter", {}, 900);
  const typed = [];
  for (const ch of "https://youtu.be/ab35") { await p.send("Input.insertText", { text: ch }); await p.sleep(70); typed.push(await p.ev("(document.querySelector('[role=dialog] input')||{}).value ?? '(champ parti)'")); }
  await p.sleep(1600);
  await rec("lien tapé à la main", `le champ après chaque touche : ${typed.filter((v, i, a) => v !== a[i - 1]).join(" → ")}`);
  await p.key("Enter", {}, 1700); await rec("Entrée après le lien tapé");
  await p.key("Escape", {}, 600);
  // Triage.
  await p.go(`${W}/lab/agency?scene=matin`, 1800);
  for (let i = 0; i < 4; i++) await p.key("ArrowDown", {}, 120);
  await rec("↓ ×4 : la ligne du tri");
  await p.key("Enter", {}, 2500); await rec("Entrée : le tri, clip 1");
  const v0 = await video();
  await p.key("ArrowRight", {}, 400); const v1 = await video(); await rec("→ (5 s plus loin)", `vidéo ${JSON.stringify(v0)} → ${JSON.stringify(v1)}`);
  await p.key("ArrowLeft", {}, 400); const v2 = await video(); await rec("← (5 s plus tôt)", `vidéo ${JSON.stringify(v2)}`);
  await p.key(" ", {}, 400); const v3 = await video(); await rec("Espace", `vidéo ${JSON.stringify(v3)}`);
  await p.key(" ", {}, 400); const v4 = await video(); await rec("Espace encore", `vidéo ${JSON.stringify(v4)}`);
  await p.key("g", {}, 700); await rec("G : gardé");
  await p.key("e", {}, 700); await rec("E : écarté");
  await p.key("z", {}, 700); await rec("Z : annulé");
  await p.key("e", {}, 700); await rec("E de nouveau");
  // The buttons themselves with the keyboard: Tab to "Garder", then Enter.
  const toKeep = await tabTo("Garder", 20); await rec(`Tab jusqu’à « Garder » (${toKeep.join(" · ")})`);
  await p.key("Enter", {}, 700); await rec("Entrée sur « Garder »");
  await p.key(" ", {}, 400); await rec("Espace, la focus sur un bouton", `vidéo ${JSON.stringify(await video())}`);
  const toLater = await tabTo("Finir plus tard", 30, true); await rec(`Maj+Tab jusqu’à « Finir plus tard » (${toLater.length})`);
  await p.key("Enter", {}, 1500); await rec("Entrée : « Finir plus tard », retour à l’accueil");
  const t1 = Date.now();
  try { const passed = await tabTo("Envoyer les", 40); await rec(`Tab jusqu’à « Envoyer les… » de la ligne d’état (${passed.length} Tab, ${((Date.now() - t1) / 1000).toFixed(1)} s)`); }
  catch (error) { await rec("Tab vers « Envoyer les… »", String(error.message).slice(0, 200)); }
  await p.go(`${W}/lab/agency`, 1800);
  for (let i = 0; i < 4; i++) await p.key("ArrowDown", {}, 120);
  await rec("↓ ×4 : « Continuer le tri »");
  await p.key("Enter", {}, 2500); await rec("Entrée : le tri reprend");
  for (let i = 0; i < 9; i++) await p.key(i % 3 === 1 ? "e" : "g", {}, 260);
  await p.sleep(900); await rec("G/E jusqu’au bout : le bilan");
  await tab(); await rec("Tab dans le bilan");
  await tab(1, true); await p.key("Enter", {}, 900); await rec("Entrée : « Ouvrir WhatsApp », étape 2");
  await p.key("Enter", {}, 1200); await rec("Entrée : « J’ai envoyé le message », Ensuite");
  const afterEnd = []; for (let i = 0; i < 4; i++) { await tab(); afterEnd.push((await p.ev(ring)).name); }
  await rec("Tab après Ensuite", afterEnd.join(" · "));
  // The requests page, by keyboard from the list.
  await p.go(`${W}/lab/agency?scene=matin`, 1800);
  await p.key("ArrowDown"); await rec("↓ : « Voir les retouches »");
  await p.key("Enter", {}, 2000); await rec("Entrée : la page des retouches");
  const toFetch = await tabTo("Télécharger les 2 clips", 40); await rec(`Tab jusqu’à « Télécharger les 2 clips » (${toFetch.length})`);
  await p.key("Enter", {}, 300); await rec("Entrée : préparation");
  await p.sleep(1300); await rec("le fichier est prêt");
  await tab(); await rec("Tab après le téléchargement");
  const toGive = await tabTo("Préparer l’envoi", 40); await rec(`Tab jusqu’à « Préparer l’envoi » (${toGive.length})`);
  await p.key("Enter", {}, 900); await rec("Entrée : renvoi ouvert");
  await p.key("Enter", {}, 900); await rec("Entrée : WhatsApp ouvert, étape 2");
  await p.key("Enter", {}, 1200); await rec("Entrée : renvoyé");
  console.log("erreurs:", p.errors); await p.close();
}

if (!reducedOnly) {
  // ── The client, 1366 × 768 ──────────────────────────────────────────────
  const { p, rec, tab, tabTo } = await session({ width: 1366, height: 768 });
  await p.go(`${W}/lab/agency?scene=matin&theme=${theme}`, 1500);
  await p.go(`${W}/lab/review/vandenbro`, 1800); await rec("client : page ouverte");
  await tab(); await rec("Tab"); await tab(); await rec("Tab : le prénom");
  for (let i = 0; i < 30; i++) await p.key("Backspace", {}, 15);
  await p.key("Enter", {}, 500); await rec("prénom vidé, Entrée");
  await p.send("Input.insertText", { text: "Maximilien-Alexandre" }); await p.sleep(200);
  await p.key("Enter", {}, 1500); await rec("Entrée : premier clip");
  const toYes = await tabTo("C’est bon", 20); await rec(`Tab jusqu’à « C’est bon » (${toYes.join(" · ")})`);
  await p.key("Enter", {}, 1200); await rec("Entrée : validé, clip 2");
  const toChange = await tabTo("À retoucher", 20); await rec(`Tab jusqu’à « À retoucher » (${toChange.join(" · ")})`);
  await p.key("Enter", {}, 900); await rec("Entrée : le formulaire");
  await tab(); await rec("Tab : première raison");
  await tab(); await p.key(" ", {}, 300); await rec("Tab, Espace : « La fin est coupée »");
  await tab(); await p.key("Enter", {}, 300); await rec("Tab, Entrée : « Erreur de texte »");
  await tabTo("Envoyer la demande", 10); await p.key("Enter", {}, 500); await rec("Entrée sur « Envoyer la demande » sans le mot");
  await p.send("Input.insertText", { text: "À 0:12, c’est 2 300 €, pas 3 200 €." }); await p.sleep(200); await rec("le mot tapé");
  await p.key("Escape", {}, 900); await rec("Échap : le formulaire se ferme");
  const toChange2 = await tabTo("À retoucher", 20); await p.key("Enter", {}, 900); await rec(`de nouveau « À retoucher » (${toChange2.length})`);
  await tab(2); await p.key("Enter", {}, 300);
  await p.send("Input.insertText", { text: "À 0:12, c’est 2 300 €, pas 3 200 €." });
  await tabTo("Envoyer la demande", 10); await p.key("Enter", {}, 1300); await rec("demande envoyée : clip 3");
  const toRefuse = await tabTo("Refuser", 20); await p.key("Enter", {}, 1200); await rec(`« Refuser » (${toRefuse.length} Tab) : clip 4`);
  for (let i = 0; i < 3; i++) { await tabTo("C’est bon", 20); await p.key("Enter", {}, 1200); }
  await rec("trois « C’est bon » : la fin");
  const toEdit = await tabTo("Changer", 20); await rec(`Tab jusqu’à « Changer » (${toEdit.join(" · ")})`);
  await p.key("Enter", {}, 1500); await rec("Entrée : la réponse à changer");
  const toBack = await tabTo("Retour à la liste", 20); await rec(`Tab jusqu’à « Retour à la liste » (${toBack.join(" · ")})`);
  await tabTo("À retoucher", 20, true); await p.key("Enter", {}, 900); await rec("« À retoucher » sur une réponse donnée");
  await p.key("Escape", {}, 900); await rec("Échap");
  const toYes2 = await tabTo("C’est bon", 20); await p.key("Enter", {}, 1500); await rec(`« C’est bon » : la fin de nouveau (${toYes2.length})`);
  // A failed answer.
  await p.go(`${W}/lab/agency?scene=matin`, 900); await p.go(`${W}/lab/review/vandenbro?panne=1`, 1800);
  await tabTo("Voir les clips", 10); await p.key("Enter", {}, 1500);
  await tabTo("C’est bon", 20); await p.key("Enter", {}, 1500); await rec("?panne=1 : la réponse n’est pas partie");
  await p.go(`${W}/lab/review/vandenbro?expire=1`, 1500); await tab(); await rec("?expire=1 : Tab");
  console.log("erreurs:", p.errors); await p.close();
}

{
  // ── Reduced motion: nothing may move after a decision ───────────────────
  const { p, rec, tabTo } = await session({ width: 1440, height: 900, reduced: true });
  // Each one with its length: a transition shortened to 0.01 ms by the reduced-motion rules is not movement.
  const anims = () => p.ev("document.getAnimations().map(a=>(a.animationName||a.transitionProperty||a.constructor.name)+' '+Math.round(a.effect?.getComputedTiming().duration??0)+'ms @'+(a.effect?.target?.className?.baseVal??a.effect?.target?.className??'').toString().slice(0,48)+' '+a.playState)");
  await p.go(`${W}/lab/agency?scene=matin&theme=${theme}`, 1800);
  await p.go(`${W}/lab/agency/triage/arriere-boutique`, 2500);
  const before = await anims();
  await p.key("g", {}, 0); const afterKey = await anims(); await p.sleep(400);
  await p.key("e", {}, 0); const afterKey2 = await anims(); await p.sleep(400);
  await tabTo("Garder", 20); await p.key("Enter", {}, 0); const afterButton = await anims(); await p.sleep(400);
  // The pointer path calls the leaving card: measured too (the one click of this script, to prove the pointer path).
  await p.click("Écarter", 0); const afterClick = await anims(); await p.sleep(400);
  await rec("mouvement réduit", `avant ${JSON.stringify(before)} | après G ${JSON.stringify(afterKey)} | après E ${JSON.stringify(afterKey2)} | après Entrée sur Garder ${JSON.stringify(afterButton)} | après un clic sur Écarter ${JSON.stringify(afterClick)}`);
  await tabTo("Finir plus tard", 30, true); await p.key("Enter", {}, 60); await rec("mouvement réduit : Finir plus tard", `animations juste après : ${JSON.stringify(await anims())}`);
  console.log("erreurs:", p.errors); await p.close();
}
writeFileSync(`${O}gate3.json`, JSON.stringify(rows, null, 1));
console.log(`\n${rows.length} étapes, captures dans ${O}`);
