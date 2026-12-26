import assert from "node:assert/strict";
import { test } from "node:test";
import { en } from "./i18n/messages/en";
import { fr } from "./i18n/messages/fr";
import { createTranslator } from "./i18n/translate";
import { describeJobFailure, fellShort } from "./job-failure";
import { RUNNING_STATUSES } from "./job-status";

test("a video that ends with only some of its clips says so on its page", () => {
  assert.equal(fellShort({ status: "completed", error_code: "clips_missing" }), true);
  // A video that stopped once, then gave everything, has nothing to tell.
  for (const code of [null, "worker_interrupted"])
    assert.equal(fellShort({ status: "completed", error_code: code }), false);
});

test("a video that gave nothing says why, and one being made has not ended", () => {
  for (const status of ["failed", "canceled"]) assert.equal(fellShort({ status, error_code: null }), true, status);
  for (const status of RUNNING_STATUSES) assert.equal(fellShort({ status, error_code: null }), false, status);
});

test("the clips delivered before our fault are counted, and nothing tells the contrary", () => {
  const { body } = describeJobFailure("clips_missing", null, createTranslator("fr", fr));
  assert.match(body, /seuls ceux-là sont décomptés/);
  assert.match(
    describeJobFailure("clips_missing", null, createTranslator("en", en)).body,
    /only those are counted/,
  );
});
