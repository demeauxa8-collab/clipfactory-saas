import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

// The site was black while the app was white because each page wrote its own colours. They read the
// app's tokens now. Two sheets still write veils and letters of their own, over a photo.
const OVER_A_PHOTO = new Set(["app-scene.module.css", "deliverable-bento.module.css"]);

const folder = new URL("../components/site/", import.meta.url);
const read = (path: string | URL) => readFileSync(path, "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const sheets = readdirSync(folder, { recursive: true, encoding: "utf8" }).filter((name) => name.endsWith(".css"));

test("no public page writes a colour of its own", () => {
  assert.ok(sheets.length > 10);
  for (const sheet of sheets.filter((name) => !OVER_A_PHOTO.has(name))) {
    const written = read(new URL(sheet, folder)).match(/#[0-9a-f]{3,8}\b|\b(?:rgb|hsl|oklch)a?\(/gi);
    assert.deepEqual(written ?? [], [], sheet);
  }
});

// Square corners were the founder's first complaint about the interface. The frames of ClipFrames are
// a few pixels wide and keep a corner of their own.
test("no public page writes a corner of its own", () => {
  for (const sheet of sheets.filter((name) => name !== "clip-frames.module.css")) {
    const written = read(new URL(sheet, folder)).match(/border-[\w-]*radius:[^;]*\d(?:px|rem)[^;]*/g) ?? [];
    assert.deepEqual(written.filter((rule) => !/calc\(var\(--radius-/.test(rule)), [], sheet);
  }
});

// A token with a typo is not an error for the browser: the text just takes the colour of its ground.
test("every colour, corner and shadow a public page reads exists", () => {
  const known = new Set(
    ["../app/workspace-themes.css", "../app/workspace.css", "../app/globals.css"].flatMap((path) =>
      [...read(new URL(path, import.meta.url)).matchAll(/(--(?:color|radius|shadow)-[\w-]+):/g)].map(([, name]) => name),
    ),
  );
  for (const sheet of sheets) {
    const asked = [...read(new URL(sheet, folder)).matchAll(/var\((--(?:color|radius|shadow)-[\w-]+)/g)].map(([, name]) => name);
    assert.deepEqual(asked.filter((name) => !known.has(name)), [], sheet);
  }
});
