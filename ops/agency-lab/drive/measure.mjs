// What contraste.mjs and gate3.mjs measure inside the page: colours, grounds, the focus ring.
export const helpers = `const cv=document.createElement('canvas');cv.width=cv.height=1;const cx=cv.getContext('2d',{willReadFrequently:true});
const rgba=c=>{cx.clearRect(0,0,1,1);cx.fillStyle='#000';cx.fillStyle=c;cx.fillRect(0,0,1,1);const d=cx.getImageData(0,0,1,1).data;return[d[0],d[1],d[2],d[3]/255]};
const over=(t,b)=>[0,1,2].map(i=>t[i]*t[3]+b[i]*(1-t[3])).concat(1);
const lum=c=>{const f=v=>{v/=255;return v<=.03928?v/12.92:((v+.055)/1.055)**2.4};return .2126*f(c[0])+.7152*f(c[1])+.0722*f(c[2])};
const ratio=(a,b)=>{const[x,y]=[lum(a),lum(b)].sort((m,n)=>n-m);return(x+.05)/(y+.05)};
const hex=c=>'#'+c.slice(0,3).map(v=>Math.round(v).toString(16).padStart(2,'0')).join('');
const ground=e=>{const s=[];for(let n=e;n;n=n.parentElement){const b=rgba(getComputedStyle(n).backgroundColor);if(b[3]>0)s.push(b);if(b[3]===1)break}let g=[255,255,255,1];for(const b of s.reverse())g=over(b,g);return g};
const vis=e=>{for(let n=e;n&&n!==document.documentElement;n=n.parentElement){const s=getComputedStyle(n);if(s.display==='none'||s.visibility==='hidden'||+s.opacity===0)return false;if(n.classList&&n.classList.contains('sr-only'))return false}const r=e.getBoundingClientRect();return r.width>0&&r.height>0};
const name=e=>(e.getAttribute('aria-label')||e.innerText||e.value||e.placeholder||e.tagName).replace(/\\s+/g,' ').trim().slice(0,40);
const top=[...document.querySelectorAll('[role=dialog]')].pop()||document.body;`;

/** The ring of the element that has the focus: how it is drawn, and its colour against what is around it. */
export const ring = `(()=>{${helpers}
const e=document.activeElement;if(!e||e===document.body)return{name:'(page)'};const r=e.getBoundingClientRect();const s=getComputedStyle(e);const a=getComputedStyle(e,'::after');
const layers=sh=>[...(sh||'').matchAll(/(rgba?\\([^)]*\\))\\s+(-?[\\d.]+)px\\s+(-?[\\d.]+)px\\s+(-?[\\d.]+)px\\s+(-?[\\d.]+)px(\\s+inset)?/g)].map(m=>({c:rgba(m[1]),spread:+m[5],inset:!!m[6]})).filter(l=>l.c[3]>0.01&&l.spread>0);
let how='',ink=null,around=[];const outside=ground(e.parentElement),inside=ground(e);
if(s.outlineStyle!=='none'&&parseFloat(s.outlineWidth)>0){how='outline';ink=over(rgba(s.outlineColor),outside);around=[outside]}
else if(/^(INPUT|TEXTAREA)$/.test(e.tagName)){how='bord';ink=over(rgba(s.borderTopColor),outside);around=[outside]}
else{const own=layers(s.boxShadow),after=layers(a.boxShadow);const L=own.length?own:after;if(L.length){how=own.length?'anneau':'anneau ::after';const ringL=L.reduce((m,l)=>l.spread>m.spread?l:m);const offset=L.find(l=>l!==ringL&&!l.inset);if(ringL.inset){ink=over(ringL.c,inside);around=[inside]}else{ink=over(ringL.c,outside);around=[outside].concat(offset?[over(offset.c,outside)]:[])}}}
const onScreen=r.width>0&&r.height>0&&r.bottom>0&&r.top<innerHeight&&r.right>0&&r.left<innerWidth;
return{name:name(e),tag:e.tagName.toLowerCase(),how,ratio:ink?+Math.min(...around.map(g=>ratio(ink,g))).toFixed(2):0,ink:ink?hex(ink):'',around:around.map(hex).join('/'),onScreen,rect:[Math.round(r.x),Math.round(r.y),Math.round(r.width),Math.round(r.height)]}})()`;

/** Every live region change, as a screen reader would be told it. Installed before the page runs. */
export const liveLog = `(()=>{window.__said=[];const sel='[aria-live]:not([aria-live=off]),[role=status],[role=alert],[role=log]';
const live=n=>{for(let e=n&&(n.nodeType===1?n:n.parentElement);e;e=e.parentElement){if(e.matches&&e.matches(sel))return e}return null};
const last=new WeakMap();const born=new WeakSet();
const mo=new MutationObserver(ms=>{const regions=new Map();for(const m of ms){for(const t of [m.target,...m.addedNodes]){let r=live(t);if(!r&&t.nodeType===1&&t.querySelector)r=t.querySelector(sel);if(!r)continue;const fresh=[...m.addedNodes].some(a=>a===r||(a.nodeType===1&&a.contains(r)));if(fresh&&!last.has(r))born.add(r);regions.set(r,true)}}
for(const r of regions.keys()){if(!r.isConnected)continue;const txt=(r.innerText||r.textContent||'').replace(/\\s+/g,' ').trim();if(txt&&last.get(r)!==txt){window.__said.push((r.getAttribute('role')||('aria-live='+r.getAttribute('aria-live')))+(born.has(r)&&r.getAttribute('role')!=='alert'?' (zone née avec son texte)':'')+' : '+txt.slice(0,170))}last.set(r,txt);born.delete(r)}});
const go=()=>mo.observe(document.documentElement,{childList:true,subtree:true,characterData:true});if(document.documentElement)go();else addEventListener('DOMContentLoaded',go)})()`;
