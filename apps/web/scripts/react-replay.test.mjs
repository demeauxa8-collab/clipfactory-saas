import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";

const require = createRequire(import.meta.url);
const reactReplay = require("./react-replay.cjs");
const file = require.resolve("next/dist/compiled/react-dom/cjs/react-dom-client.production.js");
const react = readFileSync(file, "utf8");

test("the React inside Next still needs the three repairs, and takes them", () => {
  // Fails after an update of Next: read the new `resetWorkInProgress`, `replaySuspendedUnitOfWork` and
  // `pingSuspendedRoot`. If they keep `Forked`, put the cursor back and write the call down by
  // themselves, delete react-replay and its rule.
  const repaired = reactReplay.repair(react);
  assert.ok(repaired, "react-replay was written for another React");
  assert.equal(repaired.split("workInProgress.flags &= 66060290;").length, 2);
  assert.equal(repaired.split("nextHydratableInstance = next.stateNode").length, 2);
  assert.equal(repaired.split(": (workInProgressRootPingedLanes |= pingedLanes)").length, 3);
  // The names it leans on exist in that script: a wrong one would only fail in the browser.
  for (const name of ["hydrationParentFiber = null", "nextHydratableInstance = null", "isHydrating = !1", "function popToNextHostParent("]) {
    assert.ok(react.includes(name), name);
  }
  assert.doesNotThrow(() => new Function("exports", "require", repaired));
});

test("the repair keeps every other flag React keeps", () => {
  assert.equal(66060290, 65011714 | 1048576);
  assert.match(react, /\.flags \|= 1048576\), lastPlacedIndex/);
});

test("another React is left as it is, and the build says so", () => {
  const said = [];
  assert.equal(reactReplay.call({ emitWarning: (warning) => said.push(warning.message) }, "another script"), "another script");
  assert.equal(said.length, 1);
});

test("the build repairs the script the pages use, and only that one", () => {
  const { test: which } = reactReplay.rule;
  assert.match(file, which);
  assert.doesNotMatch(file.replace("production", "development"), which);
  assert.doesNotMatch(file.replace("react-dom-client", "react-dom-server.node"), which);
});
