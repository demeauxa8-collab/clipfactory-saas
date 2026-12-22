// Gate 2: one capture of every state of the four journeys in a light theme, desktop and phone.
// `node verif-gate2.mjs encre` (default) or `node verif-gate2.mjs petrole short` for the spot-check.
import { open, OUT, WEB as W } from "./cdp.mjs";
const theme = process.argv[2] ?? "encre";
const short = process.argv[3] === "short";
const sizes = [
  { tag: "d", width: 1440, height: 900, dpr: 1 },
  { tag: "m", width: 390, height: 844, dpr: 2, touch: true },
];
let n = 0;
for (const size of sizes) {
  const p = await open(size);
  const O = `${OUT}verif/gate2-${theme}/`;
  const shot = async (name, full = false) => {
    n++;
    await p.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: 2, y: size.height - 2 });
    await p.sleep(150);
    await p.shot(`${O}${size.tag}-${name}.png`, { full });
  };
  const phone = size.tag === "m";
  await p.go(`${W}/lab/agency?scene=matin&theme=${theme}`, 2200);
  await shot("01-accueil-matin", true);
  if (phone) { await p.click("Ouvrir le menu", 800); await shot("01b-menu"); await p.key("Escape", {}, 500); }
  if (!short) for (const s of ["vide", "premier", "erreur", "charge", "grosse"]) { await p.go(`${W}/lab/agency?scene=${s}`, 1500); await shot(`02-accueil-${s}`, s !== "charge"); }
  await p.go(`${W}/lab/agency?scene=matin`, 1500); await p.ev("window.open=()=>null");
  if (!short) {
    await p.click("Clipper une vidéo", 800); await shot("03-lancer-vide");
    await p.click("css:[role=dialog] input", 100); await p.key("Enter", {}, 500); await shot("04-lancer-erreur");
    await p.paste("https://www.youtube.com/watch?v=ab35"); await p.sleep(1600); await shot("05-lancer-connu"); await p.key("Escape", {}, 500);
    await p.click("Clipper une vidéo", 800); await p.paste("https://www.youtube.com/watch?v=marcel"); await p.sleep(1600); await shot("06-lancer-pour-qui");
    await p.click("Nouveau client : Chauffe Marcel", 500); await shot("07-lancer-nouveau"); await p.key("Escape", {}, 500);
    await p.click("Clipper une vidéo", 800); await p.paste("https://www.youtube.com/watch?v=prive1"); await p.sleep(1600); await shot("08-lancer-privee"); await p.key("Escape", {}, 500);
    await p.click("Préparer la relance", 800); await shot("09-relance-1"); await p.click("Ouvrir WhatsApp", 700); await shot("10-relance-2"); await p.click("J’ai envoyé le message", 900); await shot("11-relance-fait");
    await p.click("Écrire à Nolwa", 800); await shot("12-video-bloquee", phone); await p.key("Escape", {}, 500);
  }
  await p.go(`${W}/lab/agency?scene=matin`, 1500); await p.ev("window.open=()=>null");
  await p.click("Trier", 2200); await shot("13-tri-1");
  await p.click("Garder", 1300); await shot("14-tri-garde");
  await p.click("Écarter", 1300); await shot("15-tri-ecarte");
  await p.click("Finir plus tard", 1000); await shot("16-tri-plus-tard", true);
  await p.click("Continuer le tri", 1500);
  for (let i = 0; i < 10; i++) await p.click(i % 4 === 1 ? "Écarter" : "Garder", 300);
  await p.sleep(900); await shot("17-bilan", true);
  if (!short) { await p.click("css:ul[aria-label] li button", 1200); await shot("17b-bilan-clip"); await p.key("Escape", {}, 500); }
  await p.ev("window.open=()=>null"); await p.click("Ouvrir WhatsApp", 800); await shot("18-envoi-2");
  await p.click("J’ai envoyé le message", 1000); await shot("19-ensuite", true);
  if (!short) {
    await p.go(`${W}/lab/agency/campaigns`, 1200); await shot("20-campagnes", true);
    await p.go(`${W}/lab/agency/campaigns/budget-sans-tabou`, 1200); await shot("21-retouches-avant", true);
    await p.click("Télécharger les 2 clips", 2200); await shot("22-retouches-apres", true);
    await p.ev("window.open=()=>null"); await p.click("Préparer l’envoi", 900); await shot("23-renvoi-1");
    await p.click("Ouvrir WhatsApp", 700); await shot("24-renvoi-2"); await p.click("J’ai envoyé le message", 1000); await shot("25-renvoye", true);
  }
  await p.go(`${W}/lab/agency?scene=matin`, 900); await p.go(`${W}/lab/review/vandenbro`, 1800); await shot("26-client-accueil");
  await p.click("Voir les clips", 1800); await shot("27-client-clip");
  await p.click("À retoucher", 700); await p.click("Envoyer la demande", 400); await shot("28-client-retouche-erreur");
  if (!short) {
    await p.click("Erreur de texte", 300); await p.type("À la fin, c’est 26 ans, pas 36."); await shot("29-client-retouche-ecrite");
    await p.click("Envoyer la demande", 1300); await shot("30-client-clip-2");
    await p.click("Refuser", 1200); for (let i = 0; i < 4; i++) await p.click("C’est bon", 900);
    await p.sleep(600); await shot("31-client-fin", true);
    await p.click("Changer", 1500); await shot("32-client-changer");
    await p.go(`${W}/lab/agency?scene=matin`, 900); await p.go(`${W}/lab/review/vandenbro?panne=1`, 1800); await p.click("Voir les clips", 1500); await p.click("C’est bon", 1200); await shot("33-client-panne");
    await p.go(`${W}/lab/review/vandenbro?expire=1`, 1500); await shot("34-client-expire");
  }
  console.log(size.tag, "erreurs:", p.errors);
  await p.close();
}
console.log(n, "captures dans", `${OUT}verif/gate2-${theme}/`);
