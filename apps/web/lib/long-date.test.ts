import assert from "node:assert/strict";
import { test } from "node:test";

import { longDates } from "./long-date";

test("pages read on several days say each day once", () => {
  assert.equal(longDates(["2026-12-27", "2026-12-24", "2026-12-27"], "fr"), "24 et 27 décembre 2026");
  assert.equal(longDates(["2026-12-24", "2026-12-27"], "en"), "24 and 27 December 2026");
  assert.equal(longDates(["2026-12-31", "2027-01-02"], "fr"), "31 décembre 2026 et 2 janvier 2027");
  assert.equal(longDates(["2026-12-24"], "fr"), "24 décembre 2026");
});
