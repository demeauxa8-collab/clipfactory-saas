import assert from "node:assert/strict";
import { test } from "node:test";
import { briefForClient, campaignOfBrief, campaignToGoOnWith, isTrade } from "./trade";

test("a brief is filed under its first line", () => {
  assert.deepEqual(campaignOfBrief("  Rentrée  des selliers\nDes clips de 30 s, sans musique. "), {
    name: "Rentrée des selliers",
  });
});

test("a first line too long for a name is cut between two words, or anywhere when there is only one", () => {
  const long = campaignOfBrief("mot ".repeat(60)).name;
  assert.ok(long.length <= 80 && long.endsWith("mot…"));
  const one = campaignOfBrief("x".repeat(300)).name;
  assert.ok(one.length <= 80 && one.length > 70);
});

test("a brief pasted in one piece is filed under its first sentence", () => {
  const rules = "1,20 € les 1 000 vues, TikTok et Shorts. Entre 18 et 45 secondes. Pas de gros mots.";
  assert.equal(campaignOfBrief(`CLIPS DE DÉCEMBRE. ${rules}`).name, "CLIPS DE DÉCEMBRE");
  // neither the number of a rule nor the point of a figure ends a sentence
  assert.equal(campaignOfBrief(`1. Post on TikTok only! ${rules}`).name, "1. Post on TikTok only");
  assert.equal(campaignOfBrief(`$1.20 per 1,000 views on Shorts. ${rules}`).name, "$1.20 per 1,000 views on Shorts");
});

test("only the three answers are a trade", () => {
  assert.deepEqual(["creator", "unsaid", null, "admin"].map(isTrade), [true, false, false, false]);
});

const SELLIERS = { id: "a", brief: "Rentrée des selliers\nEntre 18 et 45 secondes" };
const POTIERS = { id: "b", brief: "Les potiers du dimanche\nMets #potiers" };
const CAMPAIGNS = [POTIERS, SELLIERS];

test("the next video of a clipper goes on with the campaign of the last one, so its rules are checked again", () => {
  assert.equal(campaignToGoOnWith("clipper", CAMPAIGNS, "a", null), "a");
  // the last video had no campaign, or one that is not in the list any more
  assert.equal(campaignToGoOnWith("clipper", CAMPAIGNS, undefined, null), "");
  assert.equal(campaignToGoOnWith("clipper", CAMPAIGNS, "gone", null), "");
});

test("nobody else has a video filed for them under what they did not choose", () => {
  for (const trade of ["agency", "creator", null] as const)
    assert.equal(campaignToGoOnWith(trade, CAMPAIGNS, "a", null), "");
});

test("another brief pasted over the one offered is another campaign: the first one keeps its rules", () => {
  assert.equal(campaignToGoOnWith("clipper", CAMPAIGNS, "a", "Le marché de Noël\nEntre 20 et 30 secondes"), "");
  assert.equal(campaignToGoOnWith("clipper", CAMPAIGNS, "a", ""), "", "emptied, on the way to another one");
  assert.equal(campaignToGoOnWith("clipper", CAMPAIGNS, "a", "Rentrée des selliers\nEntre 20 et 30 secondes"), "a", "a rule was corrected");
  assert.equal(campaignToGoOnWith("clipper", [{ id: "c", brief: null }], "c", "Entre 20 et 30 s"), "c", "it had none yet");
});

test("the brief an agency wrote for one client never becomes the one of another", () => {
  const forSelliers = { text: "Entre 20 et 30 secondes", campaign: "a", client: "Selliers" };
  assert.equal(briefForClient(forSelliers, "a"), forSelliers.text);
  assert.equal(briefForClient(forSelliers, "b"), null, "the other client keeps its own");
  assert.equal(briefForClient(forSelliers, ""), null, "a new client has none yet");
  const forSomebodyNew = { ...forSelliers, campaign: "", client: "Les voiliers" };
  assert.equal(briefForClient(forSomebodyNew, ""), forSelliers.text, "their name is still being typed");
  assert.equal(briefForClient(forSomebodyNew, "b"), null);
  assert.equal(briefForClient({ ...forSomebodyNew, client: "" }, "b"), forSelliers.text, "pasted first, named after");
  assert.equal(briefForClient(null, "a"), null);
});
