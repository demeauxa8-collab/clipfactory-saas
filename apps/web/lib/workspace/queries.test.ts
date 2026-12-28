import assert from "node:assert/strict";
import { mock, test } from "node:test";

type Call = [name: string, ...args: unknown[]];
const asked: Call[] = [];

/** Notes what is asked of the database, and answers that there is nothing. */
function recorder(): unknown {
  const answer = { data: [], error: null, status: 200, count: 0 };
  return new Proxy(answer, {
    get: (_, name: string) =>
      name === "then"
        ? (resolve: (value: unknown) => void) => resolve(answer)
        : (...args: unknown[]) => {
            asked.push([name, ...args]);
            return recorder();
          },
  });
}

mock.module("@/lib/supabase/server", {
  namedExports: { createSupabaseServerClient: async () => ({ from: recorder }) },
});

const { listClips, listClipIds } = await import("@/lib/workspace/queries");

const VIDEO = "00000000-0000-4000-8000-000000000001";
const LISTS = {
  "the clips of a video": () => listClips({ jobIds: [VIDEO] }),
  "the clips of a campaign": () => listClips({ campaignId: VIDEO }),
  "the clips somebody liked": () => listClips({ campaignId: VIDEO, vote: "good" }),
  "the order of a campaign": () => listClipIds({ campaignId: VIDEO }),
};

for (const [what, list] of Object.entries(LISTS)) {
  test(`${what}: sorted on columns of the video that are read with them`, async () => {
    asked.length = 0;
    await list();
    const read = String(asked.find(([name]) => name === "select")?.[1]);
    const ofTheVideo = /jobs!inner\(([^)]*)\)/.exec(read)?.[1]?.split(",").map((column) => column.trim());
    const sorted = asked
      .filter(([name]) => name === "order")
      .flatMap(([, column]) => /^jobs\((\w+)\)$/.exec(String(column))?.[1] ?? []);
    assert.ok(sorted.length > 0);
    for (const column of sorted) assert.ok(ofTheVideo?.includes(column), `${column} is not read`);
  });
}
