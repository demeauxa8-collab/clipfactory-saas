// Small CDP driver: real clicks and keys, captures, word and control counts, screencast.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { tmpdir } from "node:os";
import { join } from "node:path";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
export { sleep };
/** Where captures and measures go: ops/agency-lab/out, which git ignores. AGENCY_OUT overrides it. */
export const OUT = (process.env.AGENCY_OUT ?? fileURLToPath(new URL("../out/run/", import.meta.url))).replace(/\/?$/, "/");
export const WEB = process.env.AGENCY_WEB ?? "http://localhost:3310";
const cssFile = fileURLToPath(new URL("./css.json", import.meta.url));
const CSS = existsSync(cssFile) ? JSON.parse(readFileSync(cssFile, "utf8")) : {};

export async function open({ width = 1440, height = 900, dpr = 1, theme = null, reduced = false, touch = null, strictSound = null } = {}) {
  const port = 9800 + Math.floor(Math.random() * 150);
  const profile = mkdtempSync(join(tmpdir(), "agency-ux-"));
  const chrome = spawn("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ["--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, "--hide-scrollbars", "--no-first-run",
      "--no-default-browser-check", "--autoplay-policy=no-user-gesture-required", "--mute-audio", "about:blank"], { stdio: "ignore" });
  let page;
  for (let i = 0; i < 80 && !page; i++) {
    try { page = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find((t) => t.type === "page"); } catch {}
    if (!page) await sleep(120);
  }
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.addEventListener("open", r); ws.addEventListener("error", j); });
  let seq = 0; const pending = new Map(); const listeners = new Map(); const errors = [];
  ws.addEventListener("message", (e) => {
    const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
    else if (m.method) {
      if (m.method === "Runtime.exceptionThrown") errors.push(m.params.exceptionDetails.exception?.description?.slice(0, 300) ?? m.params.exceptionDetails.text);
      if (m.method === "Runtime.consoleAPICalled" && m.params.type === "error") errors.push("console: " + m.params.args.map((a) => a.value ?? a.description ?? "").join(" ").slice(0, 300));
      (listeners.get(m.method) ?? []).forEach((f) => f(m.params));
    }
  });
  const send = (method, params = {}) => new Promise((r) => { const id = ++seq; pending.set(id, r); ws.send(JSON.stringify({ id, method, params })); });
  const on = (method, f) => listeners.set(method, [...(listeners.get(method) ?? []), f]);
  const ev = async (expression) => { const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true, userGesture: true }); if (r.result?.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description ?? "eval failed"); return r.result?.result?.value; };
  await send("Page.enable"); await send("Runtime.enable"); await send("Network.enable");
  // A real paste needs the clipboard, and a page that believes it has the focus.
  await send("Browser.grantPermissions", { permissions: ["clipboardReadWrite", "clipboardSanitizedWrite"], origin: WEB });
  await send("Emulation.setFocusEmulationEnabled", { enabled: true });
  if (reduced) await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
  const mobile = touch ?? width < 768;
  const size = (w = width, h = height) => send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: dpr, mobile });
  await send("Page.addScriptToEvaluateOnNewDocument", { source: `(()=>{const add=()=>{if(document.getElementById('no-dev'))return;const h=document.head||document.documentElement;if(!h)return;const s=document.createElement('style');s.id='no-dev';s.textContent='nextjs-portal{display:none!important}';h.appendChild(s)};new MutationObserver(add).observe(document,{childList:true,subtree:true});add()})()` });
  await size(); if (mobile) await send("Emulation.setTouchEmulationEnabled", { enabled: true });
  // Like an iPhone: no sound before a tap asks for it on the video itself.
  if (strictSound ?? mobile) await send("Page.addScriptToEvaluateOnNewDocument", { source: `(()=>{const play=HTMLMediaElement.prototype.play;HTMLMediaElement.prototype.play=function(){if(!this.muted&&!this.__ok){if(window.event&&window.event.type==='click'&&window.event.isTrusted)this.__ok=true;else return Promise.reject(new DOMException('no gesture','NotAllowedError'))}return play.call(this)}})()` });
  if (theme) await send("Page.addScriptToEvaluateOnNewDocument", { source: `(()=>{const add=()=>{if(document.getElementById('lab-theme'))return;const s=document.createElement('style');s.id='lab-theme';s.textContent=${JSON.stringify(CSS[theme])};const h=document.head||document.documentElement;if(h)h.appendChild(s)};new MutationObserver(add).observe(document,{childList:true,subtree:true});add()})()` });
  const api = {
    errors, send, on, ev, sleep, size, width, height,
    async go(url, wait = 900) { await send("Page.navigate", { url }); for (let i = 0; i < 200; i++) { await sleep(100); if ((await ev("document.readyState").catch(() => "")) === "complete") break; } await sleep(wait); },
    async shot(path, { full = false, clip = null } = {}) {
      let r;
      if (full) {
        const h = await ev("Math.max(document.documentElement.scrollHeight, innerHeight)");
        await size(width, h); await sleep(250);
        r = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true, clip: { x: 0, y: 0, width, height: h, scale: 1 } });
        await size(); await sleep(100);
      } else r = await send("Page.captureScreenshot", { format: "png", ...(clip ? { clip: { ...clip, scale: 1 } } : {}) });
      mkdirSync(path.replace(/\/[^/]+$/, ""), { recursive: true });
      writeFileSync(path, Buffer.from(r.result.data, "base64"));
    },
    async box(find) {
      return ev(`(()=>{const f=${JSON.stringify(find)};const vis=e=>{const r=e.getBoundingClientRect();const s=getComputedStyle(e);return r.width>0&&r.height>0&&s.visibility!=='hidden'};
        let els=f.startsWith('css:')?[...document.querySelectorAll(f.slice(4))]:[...document.querySelectorAll('a,button,input,textarea,select,summary,[role=button],[role=option],[role=radio],label')].filter(e=>((e.getAttribute('aria-label')||'')+' '+(e.innerText||e.value||'')+' '+(e.placeholder||'')).replace(/\\s+/g,' ').replace(/[\\u00a0\\u202f]/g,' ').includes(f));
        els=els.filter(vis);const e=els[0];if(!e)return null;e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return{x:r.x+r.width/2,y:r.y+r.height/2,w:r.width,h:r.height,n:els.length}})()`);
    },
    clicks: 0,
    async click(find, wait = 500) {
      const b = await api.box(find); if (!b) throw new Error("not found: " + find);
      const p = { x: b.x, y: b.y, button: "left", clickCount: 1 };
      if (mobile) { await send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: b.x, y: b.y }] }); await send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] }); }
      else { await send("Input.dispatchMouseEvent", { ...p, type: "mouseMoved" }); await send("Input.dispatchMouseEvent", { ...p, type: "mousePressed" }); await send("Input.dispatchMouseEvent", { ...p, type: "mouseReleased" }); }
      api.clicks++; await sleep(wait); return b;
    },
    async type(text) { await send("Input.insertText", { text }); await sleep(120); },
    /** Cmd+V with `text` on the clipboard: the input event says "insertFromPaste", as for a person. */
    async paste(text) {
      await ev(`navigator.clipboard.writeText(${JSON.stringify(text)})`);
      const v = { key: "v", code: "KeyV", windowsVirtualKeyCode: 86, modifiers: 4 };
      await send("Input.dispatchKeyEvent", { type: "rawKeyDown", ...v, commands: ["paste"] }); await send("Input.dispatchKeyEvent", { type: "keyUp", ...v }); await sleep(120);
    },
    async key(key, { code = key, vk = 0, mods = 0, text } = {}, wait = 250) {
      const map = { Enter: 13, Escape: 27, Tab: 9, ArrowLeft: 37, ArrowRight: 39, ArrowUp: 38, ArrowDown: 40, " ": 32, Backspace: 8 };
      const p = { key, code: key === " " ? "Space" : code, windowsVirtualKeyCode: vk || map[key] || key.toUpperCase().charCodeAt(0), modifiers: mods, ...(text ?? (key.length === 1 && !mods ? key : key === "Enter" ? "\r" : undefined) ? { text: text ?? (key === "Enter" ? "\r" : key) } : {}) };
      await send("Input.dispatchKeyEvent", { type: "keyDown", ...p }); await send("Input.dispatchKeyEvent", { type: "keyUp", ...p, text: undefined }); await sleep(wait);
    },
    /** Words and controls a person can see: in the first screen, and on the whole page. */
    count: () => ev(`(()=>{const top=document.querySelector('[role=dialog]')||document.body;const vis=e=>{for(let n=e;n&&n!==document.documentElement;n=n.parentElement){const s=getComputedStyle(n);if(s.display==='none'||s.visibility==='hidden'||+s.opacity===0)return false;if(n.classList&&(n.classList.contains('sr-only')||/srOnly/.test(n.className)))return false}return true};
      const words=t=>(t.normalize('NFC').match(/[\\p{L}\\p{N}][\\p{L}\\p{N}’'.,-]*/gu)||[]).length;
      let fold=0,page=0;const w=document.createTreeWalker(top,NodeFilter.SHOW_TEXT);while(w.nextNode()){const n=w.currentNode;if(!n.data.trim()||/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|TITLE|VIDEO)$/.test(n.parentElement.tagName)||n.parentElement.closest('nextjs-portal'))continue;if(!vis(n.parentElement))continue;const r=document.createRange();r.selectNodeContents(n);const b=r.getBoundingClientRect();if(!b.width||b.width<2)continue;const k=words(n.data);page+=k;if(b.top<innerHeight&&b.bottom>0)fold+=k}
      const c=[...top.querySelectorAll('a[href],button,input:not([type=hidden]),textarea,select,summary,[role=radio],[role=option]')].filter(e=>!e.closest('nextjs-portal')&&vis(e)&&e.getBoundingClientRect().width>2);const inFold=c.filter(e=>{const b=e.getBoundingClientRect();return b.top<innerHeight&&b.bottom>0});
      const f=c.filter(e=>/^(TEXTAREA|SELECT)$/.test(e.tagName)||(e.tagName==='INPUT'&&!/^(range|button|submit|radio|checkbox)$/.test(e.type)));
      return{motsEcran:fold,motsPage:page,choixEcran:inFold.length,choixPage:c.length,champs:f.length,hauteur:document.documentElement.scrollHeight}})()`),
    async close() { try { ws.close(); } catch {} chrome.kill(); await sleep(200); try { rmSync(profile, { recursive: true, force: true }); } catch {} },
  };
  return api;
}
