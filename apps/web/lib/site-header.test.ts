import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const css = readFileSync(new URL("../components/site/page-kit.module.css", import.meta.url), "utf8");

/** Declarations of the first rule written for exactly this selector. */
function declarations(selector: string): Record<string, string> {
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

// `.page` takes its colour from two modules, and the one that loads last wins: in production that is the
// ink of the light home page. A header that only inherits puts a black logo and menu button on black.
test("the logo and the menu button of the inner pages are readable on their dark header", () => {
  const page = declarations(".page");
  const own = declarations(".top").color;
  assert.ok(own, "the header frame sets its own text colour instead of inheriting it");
  const colour = own.replace(/^var\((--[\w-]+)\)$/, (_, name: string) => page[name] ?? "");
  const ratio = contrast(colour, page["--kit-bg"] ?? "");
  assert.ok(ratio >= 4.5, `contrast is ${ratio.toFixed(2)}, 4.5 is the minimum`);
});
