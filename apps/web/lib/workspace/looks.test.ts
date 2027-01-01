// A style is offered here, taken by the API, kept by a column and drawn by the worker. One of them
// forgotten, and the video of whoever chose it is refused, or written in another style.

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { LOOKS } from "@/lib/workspace/looks";

const ROOT = new URL("../../../../", import.meta.url).pathname;
const read = (path: string) => readFileSync(`${ROOT}${path}`, "utf8");
const names = (list: string | undefined) => [...(list ?? "").matchAll(/["']([a-z]+)["']/g)].map(([, name]) => name).sort();

test("the site, the API, the database and the worker know the same styles", () => {
  const ours = [...LOOKS].sort();
  const migrations = readdirSync(`${ROOT}db/migrations`).sort().map((name) => read(`db/migrations/${name}`)).join("\n");

  assert.deepEqual(names(/^Look = Literal\[(.+)\]$/m.exec(read("apps/api/app/schemas.py"))?.[1]), ours, "apps/api/app/schemas.py");
  assert.deepEqual(names([...migrations.matchAll(/check \(look in \((.+?)\)\)/g)].at(-1)?.[1]), ours, "db/migrations");
  const drawn = /^LOOKS: dict\[str, Look\] = \{\n(.+?)^\}/ms.exec(read("apps/worker/app/pipeline/tracks/looks.py"))?.[1] ?? "";
  assert.deepEqual([...drawn.matchAll(/^ {4}"([a-z]+)":/gm)].map(([, name]) => name).sort(), ours, "tracks/looks.py");
});
