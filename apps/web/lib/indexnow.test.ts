// The message to the search engines is refused, without a word to us, when its key is not the one the
// site serves or when an address belongs to another domain. The script is run for real, never with --send.

import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { createServer } from "node:http";
import { type AddressInfo } from "node:net";
import { after, before, test } from "node:test";
import { promisify } from "node:util";

import sitemap from "@/app/sitemap";
import { SITE } from "@/lib/site";

const WEB = new URL("../", import.meta.url).pathname;
const pages = sitemap();
let served = true;

const site = createServer(({ url }, answer) => {
  const file = `${WEB}public${url}`;
  if (url === "/sitemap.xml") {
    answer.end(pages.map((page) => `<url>\n<loc>${page.url}</loc>\n${page.lastModified ? `<lastmod>${page.lastModified}</lastmod>\n` : ""}</url>`).join("\n"));
  } else if (served && existsSync(file)) answer.end(readFileSync(file));
  else answer.writeHead(404).end();
});
before(() => new Promise<void>((ready) => site.listen(0, "127.0.0.1", ready)));
after(() => site.close());

const run = async (...options: string[]) => {
  const from = `http://127.0.0.1:${(site.address() as AddressInfo).port}`;
  const { stdout } = await promisify(execFile)(process.execPath, [`${WEB}scripts/indexnow.mjs`, "--from", from, ...options]);
  return JSON.parse(stdout) as { host: string; key: string; keyLocation: string; urlList: string[] };
};

test("the pages are announced with the key the site serves, for its own domain", async () => {
  const { host, key, keyLocation, urlList } = await run();
  assert.equal(`https://${host}`, SITE.url);
  assert.equal(keyLocation, `${SITE.url}/${key}.txt`);
  assert.equal(readFileSync(`${WEB}public/${key}.txt`, "utf8"), key);
  assert.deepEqual(urlList, pages.map((page) => page.url));
});

test("one page, or the pages changed since a day, can be announced alone", async () => {
  assert.deepEqual((await run("/tarifs")).urlList, [`${SITE.url}/tarifs`]);
  const dated = pages.filter((page) => page.lastModified && String(page.lastModified) >= "2026-12-26").map((page) => page.url);
  assert.deepEqual((await run("--since", "2026-12-26")).urlList, dated);
});

test("nothing is announced while the key is not online", async () => {
  served = false;
  await assert.rejects(run(), /answers 404: nothing sent/);
});
