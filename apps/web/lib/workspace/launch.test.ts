import assert from "node:assert/strict";
import { test } from "node:test";
import { launchRequest } from "./launch";

const one = { urls: ["https://youtu.be/aaaaaaaaaaa"], clipCount: 2, look: null };

test("the brief, the campaign and the number of clips leave with the video", () => {
  assert.deepEqual(launchRequest({ ...one, brief: "Jamais de musique", campaign: "c1" }), {
    path: "/jobs",
    page: "jobs",
    json: {
      campaign_id: "c1",
      target_clip_count: 2,
      look: null,
      posting_brief: "Jamais de musique",
      source_url: "https://youtu.be/aaaaaaaaaaa",
    },
  });
});

test("a brief that was emptied is said, one that was not shown is not", () => {
  assert.equal(launchRequest({ ...one, brief: "" }).json.posting_brief, "");
  assert.ok(!("posting_brief" in launchRequest(one).json));
  assert.ok(!("campaign_id" in launchRequest(one).json));
});

test("several videos leave together, with the same brief", () => {
  const urls = ["https://youtu.be/aaaaaaaaaaa", "https://youtu.be/bbbbbbbbbbb"];
  const sent = launchRequest({ ...one, urls, brief: "Jamais de musique" });
  assert.equal(sent.path, "/series");
  assert.deepEqual(sent.json, { target_clip_count: 2, look: null, posting_brief: "Jamais de musique", source_urls: urls });
});
