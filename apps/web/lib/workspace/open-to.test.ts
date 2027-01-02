import assert from "node:assert/strict";
import { test } from "node:test";

import { openTo } from "@/lib/workspace/open-to";

test("something is open to the accounts written down, to everyone, or to nobody", () => {
  for (const nobody of [undefined, "", " , "]) assert.equal(openTo(nobody, "a1"), false);
  assert.equal(openTo("everyone", "a1"), true);
  assert.equal(openTo("b2, a1", "a1"), true);
  assert.equal(openTo("b2,a11", "a1"), false);
});
