// Tells the search engines that read IndexNow (Bing, Yandex, Naver, Seznam, Yep, Amazon) that
// pages are new or have changed. Google does not read it. https://www.indexnow.org/documentation
//
//   node scripts/indexnow.mjs                      what would be sent, for every page of the sitemap
//   node scripts/indexnow.mjs --since 2026-12-26   only the pages dated from that day on
//   node scripts/indexnow.mjs /tarifs /faq         only these
//   node scripts/indexnow.mjs --send [the same]    sends it
//
// Nothing leaves without --send, and never automatically: run it once the live site has been
// checked, and only for pages that did change. The key is public by design, the engines read it
// on the site to know the message comes from its owner. It lives in one place, public/<key>.txt.
// To look at a build before it is online: --from http://localhost:3100 (cannot be sent).

import { readdirSync, readFileSync } from "node:fs";
import { parseArgs } from "node:util";

const SITE = "https://www.clipsfactory.app";
const PUBLIC = new URL("../public/", import.meta.url);

const { values, positionals } = parseArgs({
  allowPositionals: true,
  options: { send: { type: "boolean" }, since: { type: "string" }, from: { type: "string", default: SITE } },
});

const stop = (why) => {
  console.error(why);
  process.exit(1);
};
const read = async (path) => {
  const answer = await fetch(new URL(path, values.from));
  return answer.ok ? answer.text() : stop(`${answer.url} answers ${answer.status}: nothing sent.`);
};

if (values.send && values.from !== SITE) stop("Only what the live site serves can be announced: remove --from.");

const [key, ...others] = readdirSync(PUBLIC).flatMap((file) => file.match(/^([0-9a-f]{32})\.txt$/)?.[1] ?? []);
if (!key || others.length) stop("There must be one key file in public/, named <32 hexadecimal characters>.txt.");
if (readFileSync(new URL(`${key}.txt`, PUBLIC), "utf8") !== key) stop(`public/${key}.txt must contain its own name and nothing else.`);
if ((await read(`/${key}.txt`)) !== key) stop("The site serves another key: nothing sent.");

const pages = (await read("/sitemap.xml"))
  .split("<url>")
  .slice(1)
  .map((entry) => ({ address: entry.match(/<loc>(.+?)</)[1], day: entry.match(/<lastmod>(.{10})/)?.[1] }));
const strangers = pages.filter(({ address }) => new URL(address).origin !== SITE);
if (!pages.length || strangers.length) stop(`The sitemap must list pages of ${SITE}, and only those.`);

const asked = positionals.map((path) => new URL(path, SITE).href);
const missing = asked.filter((address) => !pages.some((page) => page.address === address));
if (missing.length) stop(`Not in the sitemap: ${missing.join(", ")}`);

const urlList = pages
  .filter(({ address, day }) => (!asked.length || asked.includes(address)) && (!values.since || day >= values.since))
  .map(({ address }) => address);
if (!urlList.length) stop("No page to announce.");

const message = { host: new URL(SITE).host, key, keyLocation: `${SITE}/${key}.txt`, urlList };
console.log(JSON.stringify(message, null, 2));

if (!values.send) {
  console.error(`${urlList.length} pages. Nothing sent: add --send.`);
} else {
  const answer = await fetch("https://api.indexnow.org/indexnow", {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify(message),
  });
  // 200: received. 202: received, the key is still to be checked.
  if (answer.status !== 200 && answer.status !== 202) stop(`Refused, ${answer.status}: ${await answer.text()}`);
  console.error(`${urlList.length} pages announced (${answer.status}).`);
}
