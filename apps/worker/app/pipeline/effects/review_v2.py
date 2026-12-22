# ruff: noqa: E501, RUF001
# Embedded portable French HTML/CSS/JavaScript template (opened from Finder, offline).
"""Blind rating page for three versions per clip; ratings leave as a JSON download."""

from __future__ import annotations

import json
from pathlib import Path

_PAGE = r"""<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Accroches et montage — notation à l’aveugle</title>
<style>
:root{
  --ground:#111317;--surface:#191c21;--raised:#20242a;--line:rgb(255 255 255 / .08);
  --text:#edeef0;--muted:#a3a9b3;--faint:#7d8590;--focus:#ffffff;
  --r-sm:8px;--r-md:12px;
  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",Arial,sans-serif;
  color-scheme:dark;
}
*{box-sizing:border-box}
body{margin:0;background:var(--ground);color:var(--text);font-size:16px;line-height:1.5;-webkit-font-smoothing:antialiased}
.wrap{max-width:1240px;margin:0 auto;padding:32px 24px 128px}
header h1{font-size:28px;line-height:1.15;letter-spacing:-.02em;margin:0 0 8px;font-weight:650;text-wrap:balance}
header p{margin:0 0 16px;color:var(--muted);max-width:68ch}
.rater{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-top:16px}
label.field{color:var(--muted);font-size:15px}
input[type=text],textarea{font:inherit;color:var(--text);background:var(--surface);border:1px solid var(--line);border-radius:var(--r-sm);padding:8px 12px}
input[type=text]{width:240px}
textarea{width:100%;min-height:72px;resize:vertical}
:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.clip{padding:32px 0;border-top:1px solid var(--line)}
.clip-head{display:flex;justify-content:space-between;align-items:baseline;gap:16px;margin-bottom:16px}
.clip h2{font-size:22px;line-height:1.2;margin:0;font-weight:650;letter-spacing:-.01em}
.clip-state{font-size:13px;color:var(--faint);font-variant-numeric:tabular-nums}
.versions{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:24px}
.version{background:var(--surface);border-radius:var(--r-md);padding:12px;box-shadow:0 0 0 1px var(--line)}
.version h3{font-size:15px;margin:0 0 8px;font-weight:600;display:flex;justify-content:space-between;align-items:center}
.media{position:relative;aspect-ratio:9/16;max-height:72vh;margin:0 auto;border-radius:var(--r-sm);overflow:hidden;background:#07080a}
video{width:100%;height:100%;display:block;object-fit:contain;background:#07080a}
.media .error{position:absolute;inset:0;display:none;place-items:center;padding:16px;text-align:center;color:var(--muted);font-size:15px}
.media.failed .error{display:grid}
.quick{font:inherit;font-size:13px;color:var(--text);background:var(--raised);border:1px solid var(--line);border-radius:999px;padding:4px 12px;cursor:pointer;transition:background-color .12s ease-out}
.quick:hover{background:#2a2f37}
.axes{margin-top:12px;display:grid;gap:8px}
.axis{display:grid;grid-template-columns:1fr auto;align-items:center;gap:8px}
.axis legend,.axis .name{font-size:13px;color:var(--muted)}
fieldset{border:0;margin:0;padding:0;min-width:0}
.scale{display:flex;width:100%;background:var(--ground);border-radius:var(--r-sm);padding:2px;box-shadow:0 0 0 1px var(--line)}
.scale input{position:absolute;opacity:0;pointer-events:none}
.scale label{flex:1;min-width:32px;height:32px;display:grid;place-items:center;font-size:13px;color:var(--muted);border-radius:6px;cursor:pointer;font-variant-numeric:tabular-nums;transition:background-color .12s ease-out,color .12s ease-out}
.scale label:hover{color:var(--text)}
.scale input:checked+label{background:var(--text);color:#111317;font-weight:650}
.scale input:focus-visible+label{outline:2px solid var(--focus);outline-offset:1px}
.verdict{margin-top:16px;display:grid;grid-template-columns:1fr 1fr;gap:16px}
.verdict .axis{grid-template-columns:1fr}
.note{margin-top:16px}
.note label{display:block;font-size:13px;color:var(--muted);margin-bottom:4px}
.bar{position:fixed;left:0;right:0;bottom:0;background:rgb(17 19 23 / .96);border-top:1px solid var(--line)}
.bar-in{max-width:1240px;margin:0 auto;padding:12px 24px;display:flex;align-items:center;gap:16px;justify-content:space-between}
.progress{font-size:15px;color:var(--muted);font-variant-numeric:tabular-nums}
.progress strong{color:var(--text)}
.download{font:inherit;font-weight:600;color:#111317;background:var(--text);border:0;border-radius:var(--r-sm);padding:12px 16px;cursor:pointer;transition:transform .12s ease-out}
.download:active{transform:scale(.97)}
.status{font-size:13px;color:var(--faint)}
@media (max-width:900px){.versions{grid-template-columns:1fr}.media{max-height:none;width:min(100%,360px)}.verdict{grid-template-columns:1fr}}
@media (max-width:480px){.wrap{padding:24px 16px 160px}header h1{font-size:24px}.bar-in{flex-wrap:wrap;padding:12px 16px}input[type=text]{width:100%}}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
</style>
</head>
<body>
<div class="wrap">
<header>
  <h1>Quelle version garderiez-vous&nbsp;?</h1>
  <p>Six extraits, trois versions chacun, dans un ordre tiré au hasard. Regardez les trois avant de noter&nbsp;: les noms des versions ne disent rien de leur fabrication. Les trois premières secondes comptent le plus, le bouton «&nbsp;Revoir le début&nbsp;» les rejoue.</p>
  <div class="rater">
    <label class="field" for="rater">Votre nom ou un pseudonyme</label>
    <input type="text" id="rater" maxlength="60" autocomplete="off">
  </div>
</header>
<main id="clips"></main>
</div>
<div class="bar" role="region" aria-label="Enregistrement">
  <div class="bar-in">
    <span class="progress" id="progress"></span>
    <span class="status" id="status" aria-live="polite"></span>
    <button class="download" id="download" type="button">Télécharger mes notes (.json)</button>
  </div>
</div>
<script>
const clips=__CLIPS__;
const study=__STUDY__;
const key='cf-hooks-montage-'+study;
const axes=[['hook','Texte de l’accroche'],['opening','Début du clip'],['rhythm','Rythme du montage'],['moment','Choix du moment']];
let state={schema_version:'2',study,rater:'',ratings:{}};
let storage=true;
try{const saved=localStorage.getItem(key);if(saved)state=JSON.parse(saved)}catch(e){storage=false}
const letters=['A','B','C'];
const root=document.getElementById('clips');
function el(tag,attrs={},text){const node=document.createElement(tag);for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);if(text!==undefined)node.textContent=text;return node}
function scale(name,current,values,labels){
  const box=el('span',{class:'scale',role:'radiogroup'});
  values.forEach((value,i)=>{
    const id=name+'-'+value;
    const input=el('input',{type:'radio',name,id,value:String(value)});
    if(String(current??'')===String(value))input.checked=true;
    const label=el('label',{for:id},labels?labels[i]:String(value));
    box.append(input,label);
  });
  return box;
}
for(const clip of clips){
  const section=el('section',{class:'clip','aria-labelledby':'t-'+clip.id});
  const head=el('div',{class:'clip-head'});
  head.append(el('h2',{id:'t-'+clip.id},'Extrait '+clip.id),el('span',{class:'clip-state',id:'s-'+clip.id}));
  section.append(head);
  const grid=el('div',{class:'versions'});
  clip.versions.forEach((file,v)=>{
    const letter=letters[v];
    const card=el('div',{class:'version'});
    const title=el('h3',{},'Version '+letter);
    const replay=el('button',{class:'quick',type:'button'},'Revoir le début');
    title.append(replay);
    const media=el('div',{class:'media'});
    const video=el('video',{controls:'',preload:'metadata',playsinline:'',src:file});
    const error=el('div',{class:'error'},'Vidéo introuvable. Gardez la page dans le même dossier que les fichiers .mp4.');
    video.addEventListener('error',()=>media.classList.add('failed'));
    let stopAt=null;
    replay.addEventListener('click',()=>{video.currentTime=0;stopAt=3;video.play()});
    video.addEventListener('timeupdate',()=>{if(stopAt!==null&&video.currentTime>=stopAt){video.pause();stopAt=null}});
    video.addEventListener('seeking',()=>{if(video.currentTime>0.05)stopAt=null});
    media.append(video,error);
    card.append(title,media);
    const fields=el('div',{class:'axes'});
    for(const [axis,label] of axes){
      const name=`${clip.id}-${letter}-${axis}`;
      const row=el('fieldset',{class:'axis'});
      row.append(el('legend',{class:'name'},label),scale(name,state.ratings[clip.id]?.[letter]?.[axis],[1,2,3,4,5]));
      row.addEventListener('change',e=>{set(clip.id,letter,axis,e.target.value)});
      fields.append(row);
    }
    const watch=el('fieldset',{class:'axis'});
    const wname=`${clip.id}-${letter}-watch`;
    watch.append(el('legend',{class:'name'},'Je regarderais jusqu’au bout'),scale(wname,state.ratings[clip.id]?.[letter]?.watch,['oui','non'],['Oui','Non']));
    watch.addEventListener('change',e=>set(clip.id,letter,'watch',e.target.value));
    fields.append(watch);
    card.append(fields);
    grid.append(card);
  });
  section.append(grid);
  const verdict=el('div',{class:'verdict'});
  for(const [field,label] of [['best','La meilleure'],['worst','La moins bonne']]){
    const box=el('fieldset',{class:'axis'});
    const name=`${clip.id}-${field}`;
    box.append(el('legend',{class:'name'},label),scale(name,state.ratings[clip.id]?.[field],letters));
    box.addEventListener('change',e=>set(clip.id,null,field,e.target.value));
    verdict.append(box);
  }
  section.append(verdict);
  const note=el('div',{class:'note'});
  const nid='n-'+clip.id;
  note.append(el('label',{for:nid},'Ce qui vous gêne ou vous plaît (facultatif)'));
  const area=el('textarea',{id:nid});
  area.value=state.ratings[clip.id]?.note??'';
  area.addEventListener('input',()=>set(clip.id,null,'note',area.value));
  note.append(area);
  section.append(note);
  root.append(section);
}
function set(clip,letter,field,value){
  state.ratings[clip]??={};
  if(letter){state.ratings[clip][letter]??={};state.ratings[clip][letter][field]=value}
  else state.ratings[clip][field]=value;
  save();
}
function done(clip){
  const r=state.ratings[clip.id]||{};
  return letters.every(l=>axes.every(([a])=>r[l]?.[a]))&&r.best;
}
function save(){
  if(storage){try{localStorage.setItem(key,JSON.stringify(state));document.getElementById('status').textContent='Enregistré sur cet appareil'}catch(e){storage=false}}
  if(!storage)document.getElementById('status').textContent='Enregistrement local impossible : téléchargez vos notes avant de fermer.';
  progress();
}
function progress(){
  let count=0;
  for(const clip of clips){const ok=done(clip);count+=ok?1:0;document.getElementById('s-'+clip.id).textContent=ok?'Noté':'À noter'}
  document.getElementById('progress').innerHTML=`<strong>${count}</strong> / ${clips.length} extraits notés`;
}
const rater=document.getElementById('rater');
rater.value=state.rater||'';
rater.addEventListener('input',()=>{state.rater=rater.value;save()});
document.getElementById('download').addEventListener('click',()=>{
  const payload={...state,exported_at:new Date().toISOString(),clips:clips.map(c=>({id:c.id,versions:Object.fromEntries(c.versions.map((f,i)=>[letters[i],f]))}))};
  const blob=new Blob([JSON.stringify(payload,null,2)+'\n'],{type:'application/json'});
  const url=URL.createObjectURL(blob);
  const a=document.createElement('a');a.href=url;a.download='hooks-montage-ratings.json';a.click();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
  document.getElementById('status').textContent='Fichier téléchargé';
});
document.addEventListener('play',event=>{for(const v of document.querySelectorAll('video'))if(v!==event.target)v.pause()},true);
if(!storage)document.getElementById('status').textContent='Enregistrement local impossible : téléchargez vos notes avant de fermer.';
progress();
</script>
</body>
</html>
"""


def write_blind_review_v2(clips: list[dict], output: Path, study: str) -> Path:
    """``clips``: [{id, versions: [file, file, file]}] with local MP4 names only."""
    if not clips or len({c["id"] for c in clips}) != len(clips):
        raise ValueError("distinct_clips_required")
    names = []
    for clip in clips:
        if len(clip["versions"]) != 3:
            raise ValueError("three_versions_required")
        for name in clip["versions"]:
            if (
                Path(name).name != name
                or not name.endswith(".mp4")
                or not (output / name).is_file()
            ):
                raise ValueError("review_media_must_be_local_mp4")
            names.append(name)
    if len(set(names)) != len(names):
        raise ValueError("distinct_video_files_required")
    data = json.dumps(clips, ensure_ascii=True).replace("<", "\\u003c")
    label = json.dumps(study, ensure_ascii=True).replace("<", "\\u003c")
    page = output / "index.html"
    page.write_text(_PAGE.replace("__CLIPS__", data).replace("__STUDY__", label), encoding="utf-8")
    return page
