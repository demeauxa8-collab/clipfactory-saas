import assert from "node:assert/strict";
import { test } from "node:test";

import { formatRelative, inOneLine } from "./format";

test("on a phone, no line starts with a dot and no time is cut in two", () => {
  const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000);
  for (const locale of ["fr", "en"] as const)
    for (const minutes of [1, 35, 8 * 60, 3 * 24 * 60]) assert.ok(!formatRelative(ago(minutes), locale).includes(" "));
  assert.equal(formatRelative(ago(35), "fr").replace(/\s/g, " "), "il y a 35 min");
  assert.equal(inOneLine(["Nolwa en live", null, "14 min", undefined, false]), "Nolwa en live\u00a0· 14 min");
});
