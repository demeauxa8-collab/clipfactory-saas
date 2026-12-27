import assert from "node:assert/strict";
import { test } from "node:test";
import { askUntilStopped, isBehind, WAITS_MS, type Progress } from "./follow";

const shown: Progress = { status: "rendering", step: "render", ready: 1 };

test("the page is behind when the video ended, changed step or gave a clip since it was read", () => {
  assert.equal(isBehind(shown, { ...shown }), false);
  assert.equal(isBehind(shown, { ...shown, status: "completed" }), true);
  assert.equal(isBehind(shown, { ...shown, step: "render_qc" }), true);
  assert.equal(isBehind(shown, { ...shown, ready: 2 }), true);
});

test("a page that never comes is asked for again, less and less often, then the customer is told", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: 0 });
  const asked: number[] = [];
  let gaveUpAt: number | null = null;
  askUntilStopped(
    () => asked.push(Date.now()),
    () => (gaveUpAt = Date.now()),
  );
  for (let second = 0; second < 60; second++) t.mock.timers.tick(1000);
  assert.deepEqual(asked, [0, 4000, 10_000]);
  assert.equal(gaveUpAt, WAITS_MS.reduce((sum, wait) => sum + wait));
});

test("a page that has come is not asked for again", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let asked = 0;
  const stop = askUntilStopped(
    () => asked++,
    () => assert.fail("it came"),
  );
  t.mock.timers.tick(WAITS_MS[0]!);
  stop();
  t.mock.timers.tick(60_000);
  assert.equal(asked, 2);
});
