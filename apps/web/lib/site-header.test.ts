import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

/** Declarations of the first rule written for exactly this selector. */
function declarations(css: string, selector: string): Record<string, string> {
  const body = css.split(`\n${selector} {`)[1]?.split("}")[0] ?? "";
  return Object.fromEntries(
    body
      .replace(/\/\*[\s\S]*?\*\//g, "")
      .split(";")
      .map((line) => line.split(/:(.*)/s).map((part) => part.trim()))
      .filter(([name, value]) => name && value),
  );
}

function luminance(hex: string): number {
  const [r = 0, g = 0, b = 0] = (hex.match(/[0-9a-f]{2}/gi) ?? [])
    .map((channel) => parseInt(channel, 16) / 255)
    .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (light + 0.05) / (dark + 0.05);
}

const themes = read("../app/workspace-themes.css");
const app = declarations(themes, '[data-theme-preview="blanc"]');
const inApp = (value = "") => value.replace(/^var\((--[\w-]+)\)$/, (_, name: string) => app[name] ?? "");

test("the site wears the white of the app", () => {
  assert.match(themes, /\[data-site\],\n\[data-theme-preview="blanc"\] \{/);
});

// Two stylesheets colour a page, and the one that loads last wins: a bar that only inherits once put a black
// logo on black. It names both of its colours, and they are the app's.
test("the logo and the links of the site's bar are readable on it", () => {
  const css = read("../components/prototypes/redesign/apple-edit-axis.module.css");
  const bar = declarations(css, ".header");
  const [paper, ink, link] = [bar.background, bar.color, declarations(css, ".signIn").color].map(inApp) as [string, string, string];
  assert.match(paper, /^#[0-9a-f]{6}$/i);
  for (const colour of [ink, link]) {
    const ratio = contrast(colour, paper);
    assert.ok(ratio >= 4.5, `contrast is ${ratio.toFixed(2)}, 4.5 is the minimum`);
  }
});
