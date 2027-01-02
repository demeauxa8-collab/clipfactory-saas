"""Build an offline, private listening sheet; never claims automatic human review."""

from __future__ import annotations

import json
from pathlib import Path


def build_review(output: Path, reference_seconds: float) -> Path:
    manifest = json.loads((output / "manifest.json").read_text())
    data = []
    for source in manifest:
        reference = json.loads((output / "references" / source["id"] / "majority.json").read_text())
        engines = []
        for path in sorted((output / "raw" / source["id"]).glob("*.json")):
            raw = json.loads(path.read_text())
            if raw["http_status"] != 200:
                continue
            payload = raw["payload"]
            engines.append(
                {
                    "engine": raw["model"],
                    "text": payload["text"],
                    "first_segments": payload.get("segments", [])[:3],
                    "last_segments": payload.get("segments", [])[-3:],
                }
            )
        data.append(
            {
                "source": source["id"],
                "audio_sha256": source["audio_sha256"],
                "audio": "../audio/" + source["id"] + ".mp3",
                "end_seconds": reference_seconds,
                "duration": source["duration"],
                "draft": reference["text"],
                "engines": engines,
                "disagreements": reference["disagreements"],
            }
        )
    encoded = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    html = """<!doctype html><html lang="fr"><meta charset="utf-8">
<title>ASR — références à corriger à l'écoute</title>
<style>body{font:17px system-ui;max-width:1000px;margin:40px auto;padding:0 20px}
section{border-top:1px solid #bbb;margin-top:30px;padding:20px 0}textarea{width:100%;height:220px}
pre{white-space:pre-wrap}button{padding:10px;margin:8px}audio{display:block;width:100%}
.notice{background:#fff3ca;padding:18px}</style>
<h1>Références audio : correction humaine requise</h1>
<p class="notice">Le vote automatique est provisoire. Écouter les __SECONDS__ premières secondes
de chaque extrait, corriger les mots réellement prononcés (y compris les hésitations),
puis exporter la référence. Vérifier aussi les 10 premières et dernières secondes pour
les hallucinations. La page n'envoie aucune donnée sur le réseau.</p><main></main>
<script id="data" type="application/json">__DATA__</script><script>
const data=JSON.parse(document.querySelector('#data').textContent);
for(const entry of data){
 const section=document.createElement('section');
 const title=document.createElement('h2');title.textContent=entry.source;section.append(title);
 const audio=document.createElement('audio');audio.controls=true;audio.src=entry.audio;
 section.append(audio);
 let stopAt=entry.end_seconds;
 audio.ontimeupdate=()=>{if(audio.currentTime>=stopAt)audio.pause()};
 for(const [label,start,end] of [
  ['Référence 0-__SECONDS__ s',0,entry.end_seconds],
  ['Début (10 s)',0,10],['Fin (10 s)',Math.max(0,entry.duration-10),entry.duration]]){
  const replay=document.createElement('button');replay.textContent=label;
  replay.onclick=()=>{stopAt=end;audio.currentTime=start;audio.play()};section.append(replay);
 }
 const text=document.createElement('textarea');text.value=entry.draft;section.append(text);
 const label=document.createElement('label'), check=document.createElement('input');
 check.type='checkbox';
 label.append(check,' J\u2019ai corrigé ces __SECONDS__ secondes en les écoutant.');
 section.append(label);
 const edges=document.createElement('textarea');edges.placeholder=
  'Notes après écoute du début et de la fin : hallucinations, traductions, doute par moteur.';
 section.append(edges);
 const edgeLabel=document.createElement('label'), edgeCheck=document.createElement('input');
 edgeCheck.type='checkbox';edgeLabel.append(edgeCheck,' J\u2019ai écouté les deux bords.');
 section.append(edgeLabel);
 const exportButton=document.createElement('button');
 exportButton.textContent='Exporter la référence corrigée';
 exportButton.onclick=()=>{
  if(!check.checked){alert('La correction à l\u2019écoute doit être terminée.');return}
  const result={status:'audio_reviewed',audio_sha256:entry.audio_sha256,
   start_seconds:0,end_seconds:entry.end_seconds,text:text.value,
   hallucination_review:edgeCheck.checked?{status:'audio_reviewed',notes:edges.value}:null,
   reviewed_by:'human_audio_review',reviewed_at:new Date().toISOString()};
  const link=document.createElement('a');link.download=entry.source+'-reviewed.json';
  link.href=URL.createObjectURL(new Blob(
   [JSON.stringify(result,null,2)],{type:'application/json'}));
  link.click();URL.revokeObjectURL(link.href);
 };section.append(exportButton);
 const details=document.createElement('details'), summary=document.createElement('summary');
 summary.textContent='Comparer les moteurs et leurs bords';details.append(summary);
 for(const engine of entry.engines){
  const h=document.createElement('h3');h.textContent=engine.engine;
  const pre=document.createElement('pre');pre.textContent=engine.text;details.append(h,pre)}
 const disagreements=document.createElement('pre');
 disagreements.textContent=JSON.stringify(entry.disagreements,null,2);
 details.append(disagreements);section.append(details);document.querySelector('main').append(section);
}
</script></html>""".replace("__DATA__", encoded).replace("__SECONDS__", str(reference_seconds))
    target = output / "review" / "index.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html)
    return target
