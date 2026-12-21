# ruff: noqa: E501, RUF001
# Embedded portable French HTML/CSS/JavaScript template.
"""Portable blind pairs; ratings leave the browser as a downloadable JSON file."""

from __future__ import annotations

import json
from pathlib import Path

_PAGE = r"""<!doctype html><html lang="fr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Comparaison de montage</title>
<style>body{font:16px system-ui;background:#101319;color:#f2f3f5;margin:0 auto;padding:32px 20px;max-width:980px}h1{font-size:28px}p{color:#afb6c3;line-height:1.5}.pair{padding:24px 0;border-top:1px solid #303642}.versions{display:flex;gap:24px;flex-wrap:wrap}.version{flex:1;min-width:230px}video{width:100%;max-height:590px;background:#050609;border-radius:12px}label{display:block;margin:12px 0}select,textarea,button,input{font:inherit;background:#202733;color:white;border:1px solid #505c70;border-radius:7px;padding:8px}textarea{width:95%;min-height:55px}button{background:#d7ff70;color:#162000;font-weight:650;cursor:pointer;margin:8px 0}header{padding-bottom:25px}#status{position:sticky;bottom:0;background:#101319;padding:12px 0}small{color:#b4bdcb}</style>
<header><h1>Quel montage garderiez-vous ?</h1><p>Six extraits, deux versions chacun. Regardez A et B avant de noter. L’ordre est mélangé et les variantes ne sont pas nommées. Il n’y a pas de bonne réponse.</p><label>Votre identifiant d’évaluateur (un pseudonyme suffit) <input id="rater" maxlength="60" autocomplete="off"></label><small>Les réponses sont conservées sur cet appareil. Téléchargez le fichier JSON pour les transmettre ; rien n’est envoyé automatiquement.</small></header><main id="pairs"></main>
<div id="status"><button id="download">Télécharger mes notes (.json)</button><span id="progress"></span></div>
<script>
const pairs=__PAIRS__;
const key='cf-effects-'+__STUDY__;
let state={schema_version:'1',study:__STUDY__,rater:'',ratings:{}};
try {const saved=localStorage.getItem(key);if(saved)state=JSON.parse(saved)} catch(error){console.warn('Sauvegarde locale indisponible',error)}
const root=document.querySelector('#pairs');
function options(labels){return '<option value="">— Choisir —</option>'+labels.map(([value,label])=>`<option value="${value}">${label}</option>`).join('')}
for(const pair of pairs){
 const section=document.createElement('section');section.className='pair';section.dataset.pair=pair.id;
 const title=document.createElement('h2');title.textContent='Extrait '+pair.id;section.append(title);
 const versions=document.createElement('div');versions.className='versions';
 for(const side of ['A','B']){
  const box=document.createElement('div');box.className='version';
  const h=document.createElement('h3');h.textContent='Version '+side;box.append(h);
  const video=document.createElement('video');video.controls=true;video.preload='metadata';video.playsInline=true;video.src=pair[side];box.append(video);
  const cheap=document.createElement('label');cheap.textContent='Impression « fait cheap » (1 = pas du tout, 5 = beaucoup) ';
  const select=document.createElement('select');select.dataset.field=side+'_cheap';select.innerHTML=options([1,2,3,4,5].map(x=>[x,x]));cheap.append(select);box.append(cheap);
  const watch=document.createElement('label');watch.textContent='Je regarderais jusqu’au bout ';
  const w=document.createElement('select');w.dataset.field=side+'_watch';w.innerHTML=options([['yes','Oui'],['no','Non']]);watch.append(w);box.append(watch);versions.append(box);
 }
 section.append(versions);
 const preference=document.createElement('label');preference.textContent='Ma préférence ';
 const choice=document.createElement('select');choice.dataset.field='preference';choice.innerHTML=options([['A','Version A'],['B','Version B'],['tie','Égalité']]);preference.append(choice);section.append(preference);
 const note=document.createElement('textarea');note.dataset.field='note';note.placeholder='Ce qui vous gêne ou vous plaît (facultatif)';section.append(note);
 for(const field of section.querySelectorAll('[data-field]')){
  field.value=state.ratings[pair.id]?.[field.dataset.field]??'';
  field.addEventListener('input',()=>{state.ratings[pair.id]??={};state.ratings[pair.id][field.dataset.field]=field.value;save()});
 }
 root.append(section);
}
function save(){try{localStorage.setItem(key,JSON.stringify(state))}catch(error){document.querySelector('#progress').textContent='Sauvegarde locale indisponible : téléchargez vos notes.';return}progress()}
function progress(){const count=Object.values(state.ratings).filter(r=>r.preference).length;document.querySelector('#progress').textContent=` ${count} / ${pairs.length} préférences renseignées`}
const rater=document.querySelector('#rater');rater.value=state.rater;rater.addEventListener('input',()=>{state.rater=rater.value;save()});
document.querySelector('#download').addEventListener('click',()=>{
 const payload={...state,exported_at:new Date().toISOString(),pairs:pairs.map(p=>({id:p.id,A:p.A,B:p.B}))};
 const blob=new Blob([JSON.stringify(payload,null,2)+'\n'],{type:'application/json'});
 const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='effects-ratings.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);
});
document.addEventListener('play',event=>{for(const video of document.querySelectorAll('video'))if(video!==event.target)video.pause()},true);
progress();
</script></html>"""


def write_blind_review(pairs: list[dict], output: Path, study: str) -> None:
    if len(pairs) != 6 or len({p["id"] for p in pairs}) != 6:
        raise ValueError("six_distinct_pairs_required")
    filenames = []
    for pair in pairs:
        for side in ("A", "B"):
            name = pair[side]
            if (
                Path(name).name != name
                or not name.endswith(".mp4")
                or not (output / name).is_file()
            ):
                raise ValueError("review_media_must_be_local_mp4")
            filenames.append(name)
    if len(set(filenames)) != 12:
        raise ValueError("twelve_distinct_videos_required")
    # Escape script delimiters even if labels come from a caller-owned manifest.
    data = json.dumps(pairs, ensure_ascii=True).replace("<", "\\u003c")
    label = json.dumps(study, ensure_ascii=True).replace("<", "\\u003c")
    output.joinpath("index.html").write_text(
        _PAGE.replace("__PAIRS__", data).replace("__STUDY__", label)
    )
