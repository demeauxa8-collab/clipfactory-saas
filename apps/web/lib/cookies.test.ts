import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

const ROOT = join(import.meta.dirname, "..");
/** Read by the app, set by nothing yet: the day a page sets it, it leaves this list. */
const NEVER_SET = new Set(["cf_locale"]);

function* sources(folder: string): Generator<string> {
  for (const entry of readdirSync(join(ROOT, folder), { withFileTypes: true })) {
    const path = join(folder, entry.name);
    if (entry.isDirectory()) yield* sources(path);
    else if (/\.tsx?$/.test(entry.name) && !entry.name.includes(".test.")) yield readFileSync(join(ROOT, path), "utf8");
  }
}

test("whatever we leave in a browser is named in the privacy policy, in both languages", () => {
  const kept = new Set(
    ["app", "components", "lib"].flatMap((folder) =>
      [...sources(folder)].flatMap((source) => [...source.matchAll(/"(cf_[a-z_]+)"/g)].map(([, name]) => name)),
    ),
  );
  assert.ok(kept.has("cf_app_theme"), "the search finds nothing any more: check how the names are written");
  for (const locale of ["fr", "en"]) {
    const policy = readFileSync(join(ROOT, `content/legal.${locale}.json`), "utf8");
    const missing = [...kept].filter((name) => !NEVER_SET.has(name) && !policy.includes(name));
    assert.deepEqual(missing, [], locale);
  }
});
