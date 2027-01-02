import assert from "node:assert/strict";
import { test } from "node:test";
import { BRIEF_MAX, breaksItsBrief, briefLeft, byVerdict, captionOf, readChecks, readRules, tagsOf, withTags } from "./brief";

test("a brief is counted like the API does: spaces around it are free, an emoji is one", () => {
  assert.equal(briefLeft("  🎬🎬 \n"), BRIEF_MAX - 2);
  assert.equal(briefLeft("a".repeat(BRIEF_MAX + 1)), -1);
});

test("a brief nobody read is not a brief without rules", () => {
  assert.equal(readRules(null), null);
  assert.deepEqual(readRules([]), []);
  assert.deepEqual(readRules([{ brief: "30 s max", kind: "length", high: 30 }, { kind: "clip" }, "?"]), [
    { brief: "30 s max", kind: "length" },
  ]);
});

test("what this page does not understand is left to its owner, never called kept", () => {
  const [unknown] = readChecks([{ brief: "Pas de politique", kind: "topic", verdict: "ok", words: "élections" }]);
  assert.deepEqual(unknown, { brief: "Pas de politique", kind: "yours", verdict: "yours", words: [], seconds: null });
  assert.deepEqual(readChecks(undefined), []);
});

test("one broken rule is enough", () => {
  const checks = readChecks([
    { brief: "20 à 40 s", kind: "length", verdict: "kept", seconds: 31 },
    { brief: "Ne pas dire casino", kind: "clip", verdict: "broken", words: ["casino"] },
  ]);
  assert.equal(breaksItsBrief(checks), true);
  assert.equal(breaksItsBrief(checks.slice(0, 1)), false);
});

test("what is done around the post is never counted among the rules a clip keeps", () => {
  const { broken, open, kept, posting } = byVerdict(
    readChecks([
      { brief: "18 à 45 s", kind: "length", verdict: "broken", seconds: 17 },
      { brief: "Dis « live »", kind: "clip", verdict: "kept", words: ["live"] },
      { brief: "On voit Nolwa", kind: "clip", verdict: "yours" },
      { brief: "Mets #nolwa", kind: "tags", verdict: "kept", words: ["#nolwa"] },
      { brief: "Envoie ton lien avant minuit", kind: "yours", verdict: "yours" },
    ]),
  );
  const words = (part: { brief: string }[]) => part.map(({ brief }) => brief);
  assert.deepEqual([words(broken), words(kept), words(open)], [["18 à 45 s"], ["Dis « live »"], ["On voit Nolwa"]]);
  assert.deepEqual(words(posting), ["Mets #nolwa", "Envoie ton lien avant minuit"]);
});

test("a copied text carries what its campaign wants", () => {
  const checks = readChecks([
    { brief: "Mets #lumen et @lumenapp", kind: "tags", verdict: "yours", words: ["#lumen", "@lumenapp"] },
    { brief: "Écris « Lien en bio »", kind: "tags", verdict: "yours", words: ["Lien en bio"] },
    { brief: "Dis son nom", kind: "clip", verdict: "kept", words: ["Lumen"] },
  ]);
  assert.deepEqual(tagsOf(checks), ["#lumen", "@lumenapp", "Lien en bio"]);
  assert.equal(withTags("Il a tout perdu", tagsOf(checks)), "Il a tout perdu\n\nLien en bio\n\n#lumen @lumenapp");
  assert.equal(withTags("Il a tout perdu", []), "Il a tout perdu");
});

test("the clip that was kept has its caption ready, with what the campaign wants in it", () => {
  const checks = readChecks([{ brief: "Mets #lumen", kind: "tags", verdict: "yours", words: ["#lumen"] }]);
  assert.equal(captionOf({ text: "Il a tout perdu", otherTexts: ["Une nuit dehors"], checks }), "Il a tout perdu\n\n#lumen");
  assert.equal(captionOf({ text: null, otherTexts: ["Une nuit dehors"], checks }), "Une nuit dehors\n\n#lumen");
  // no text was written for this one: the post is still not paid without its tag
  assert.equal(captionOf({ text: null, otherTexts: [], checks }), "#lumen");
});

test("without a campaign that wants something in the post, no caption is put forward", () => {
  const checks = readChecks([{ brief: "20 à 40 s", kind: "length", verdict: "kept", seconds: 31 }]);
  assert.equal(captionOf({ text: "Il a tout perdu", otherTexts: [], checks }), null);
  assert.equal(captionOf({ text: "Il a tout perdu", otherTexts: [], checks: [] }), null);
});
