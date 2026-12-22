// The four themes of the signed-in app: complete, readable, and the only place
// where a colour is written. Run with `npm test`; needs nothing installed.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

const WEB = fileURLToPath(new URL("..", import.meta.url));
const read = (path) => readFileSync(join(WEB, path), "utf8");
const css = read("app/workspace-themes.css");
const source = read("lib/workspace/theme.ts");
const ids = [...source.match(/APP_THEMES = \[(.*?)\]/s)[1].matchAll(/"(\w+)"/g)].map((match) => match[1]);

const declarations = (block) =>
  Object.fromEntries([...block.matchAll(/^\s*(--[\w-]+|color-scheme):\s*([^;]+);/gm)].map((match) => [match[1], match[2]]));
const themes = Object.fromEntries(
  ids.map((id) => {
    const block = css.match(new RegExp(`\\n\\[data-theme-preview="${id}"\\] \\{([^}]*)\\}`));
    assert.ok(block, `no block for ${id}`);
    return [id, declarations(block[1])];
  }),
);
const registered = Object.keys(declarations(css.match(/@theme \{([^}]*)\}/)[1]));

// ── Colour ──────────────────────────────────────────────────────────────────
const rgb = (hex) => [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16));
const luminance = (color) => {
  const [r, g, b] = color.map((v) => (v / 255 <= 0.03928 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a, b) => {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
};
const over = (top, ground, alpha) => top.map((v, at) => v * alpha + ground[at] * (1 - alpha));

// [text, ground]: 4.5:1. The states of a row, a button and a badge included.
const TEXT = [
  ...["background", "surface", "popover", "muted"].flatMap((ground) => [
    ["foreground", ground],
    ["muted-foreground", ground],
  ]),
  ...["background", "surface", "popover", "primary-soft"].map((ground) => ["primary", ground]),
  ...["background", "surface", "popover", "destructive-soft"].map((ground) => ["destructive", ground]),
  ["popover-foreground", "popover"],
  ["ok", "surface"],
  ["ok", "ok-soft"],
  ["wait", "surface"],
  ["wait", "wait-soft"],
  ...["primary-soft", "ok-soft", "wait-soft", "destructive-soft"].flatMap((ground) => [["foreground", ground]]),
  ["muted-foreground", "primary-soft"],
  ["action-foreground", "action"],
  ["action-foreground", "action-hover"],
  ["primary-foreground", "primary"],
  ["primary-foreground", "primary-hover"],
  ["accent-foreground", "accent"],
  ["film-foreground", "film"],
  ["film-foreground", "film-action"],
  ...["rail", "rail-muted", "rail-surface"].flatMap((ground) => [
    ["rail-foreground", ground],
    ["rail-muted-foreground", ground],
  ]),
  ["rail-primary", "rail"],
  ["rail-primary", "rail-muted"],
];
// [shape, ground]: 3:1 for what must be seen to be used.
const SHAPES = [
  ...["background", "surface", "popover"].flatMap((ground) => [
    ["input", ground],
    ["action", ground],
    ["ring", ground],
  ]),
  ["primary", "track"],
  ["tick", "track"],
  ["rail-primary", "rail"],
  ["rail-input", "rail-surface"],
];

describe("each theme", () => {
  it("is known to the database and the API", () => {
    const sql = readFileSync(join(WEB, "../../db/migrations/20261222140000_profile_app_theme.sql"), "utf8");
    const api = readFileSync(join(WEB, "../api/app/schemas.py"), "utf8");
    for (const list of [sql.match(/app_theme in \(([^)]*)\)/)[1], api.match(/AppTheme = Literal\[([^\]]*)\]/)[1]])
      assert.deepEqual([...list.matchAll(/["'](\w+)["']/g)].map((match) => match[1]), ids);
  });

  for (const id of ids) {
    const theme = themes[id];
    const color = (name) => {
      const value = theme[`--color-${name}`];
      assert.match(value ?? "", /^#[0-9a-f]{6}$/, `${id}: --color-${name}`);
      return rgb(value);
    };

    it(`${id} sets every token`, () => {
      assert.deepEqual(Object.keys(theme).sort(), Object.keys(themes.montage).sort());
      for (const name of registered) assert.ok(theme[name], `${id} lacks ${name}`);
      const { "--color-background": ground } = theme;
      assert.equal(theme["color-scheme"], luminance(rgb(ground)) < 0.2 ? "dark" : "light");
    });

    it(`${id} is readable in every state`, () => {
      const low = [];
      const check = (label, a, b, minimum) => {
        const ratio = contrast(a, b);
        if (ratio < minimum) low.push(`${label} ${ratio.toFixed(2)} < ${minimum}`);
      };
      for (const [ink, ground] of TEXT) check(`${ink} on ${ground}`, color(ink), color(ground), 4.5);
      for (const [shape, ground] of SHAPES) check(`${shape} beside ${ground}`, color(shape), color(ground), 3);
      for (const ground of ["background", "surface"]) {
        // The 18% wash of selected text.
        check(`selection on ${ground}`, color("foreground"), over(color("primary"), color("surface"), 0.18), 4.5);
        // Disabled controls are exempt from WCAG; they must still be seen.
        check(
          `disabled action on ${ground}`,
          over(color("action-foreground"), color(ground), 0.5),
          over(color("action"), color(ground), 0.5),
          2,
        );
      }
      assert.deepEqual(low, []);
    });

    it(`${id} has no violet`, () => {
      for (const [name, value] of Object.entries(theme)) {
        if (!/^#/.test(value)) continue;
        const [r, g, b] = rgb(value);
        const max = Math.max(r, g, b);
        const span = max - Math.min(r, g, b);
        if (span < 24) continue;
        const hue = (60 * (max === r ? ((g - b) / span + 6) % 6 : max === g ? (b - r) / span + 2 : (r - g) / span + 4)) % 360;
        assert.ok(hue < 225 || hue > 340, `${id} ${name} ${value}: hue ${Math.round(hue)}`);
      }
    });

    it(`${id} colours the browser's bar like the top bar`, () => {
      assert.equal(source.match(new RegExp(`${id}: "(#\\w+)"`))[1], theme["--color-surface"]);
    });
  }
});

describe("the app", () => {
  const files = ["components/workspace", "components/agency", "components/product", "app/app", "app/lab", "lib/workspace"]
    .flatMap((folder) => readdirSync(join(WEB, folder), { recursive: true, withFileTypes: true }))
    .filter((entry) => entry.isFile() && /\.(tsx?|css)$/.test(entry.name))
    .map((entry) => join(entry.parentPath, entry.name));
  files.push(join(WEB, "app/workspace.css"));

  const palette =
    "white|black|slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose";
  const written = new RegExp(
    `#[0-9a-f]{3,8}\\b|\\b(?:rgba?|hsla?|oklch|oklab|hwb)\\(|-(?:${palette})(?:-\\d{2,3})?(?:/\\d+)?(?=["'\`\\s])`,
    "i",
  );
  const PREFIX = "bg|text|border|ring|ring-offset|fill|stroke|outline|divide|decoration|caret|accent|placeholder|from|via|to|shadow";

  it("writes no colour of its own", () => {
    const found = [];
    for (const file of files) {
      if (file.endsWith("lib/workspace/theme.ts")) continue; // checked against the CSS above
      readFileSync(file, "utf8")
        .split("\n")
        .forEach((line, at) => {
          if (written.test(line)) found.push(`${relative(WEB, file)}:${at + 1} ${line.trim()}`);
        });
    }
    assert.deepEqual(found, []);
  });

  it("only uses colours every theme has", () => {
    const names = new Set(Object.keys(themes.montage).map((name) => name.replace("--color-", "")));
    const stems = "foreground|background|surface|popover|muted|border|input|action|primary|ring|accent|track|tick|ok|wait|destructive|success|danger|rail|film|scrim|secondary|card|warn|brand";
    const used = new RegExp(`(?<=["'\`\\s:])(?:${PREFIX})-((?:${stems})(?:-[a-z]+)*)(?=["'\`\\s/!])`, "g");
    for (const file of files)
      for (const [, name] of readFileSync(file, "utf8").matchAll(used))
        assert.ok(names.has(name), `${relative(WEB, file)}: ${name}`);
  });
});
