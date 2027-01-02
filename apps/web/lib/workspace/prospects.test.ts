import assert from "node:assert/strict";
import { test } from "node:test";
import {
  afterYes,
  byTurn,
  clipGoesAlong,
  dayIn,
  draftsOf,
  handleOf,
  holesIn,
  isEmail,
  minutesIn,
  networkOf,
  noticeOf,
  readLetter,
  roadTo,
  sortLinks,
  turnOf,
  type Standing,
} from "./prospects";
import { youtubeId } from "./video";

const TODAY = "2026-12-29";
const standing = (more: Partial<Standing["prospect"]> = {}, letters: Standing["letters"] = [], clip: Standing["clip"] = true) =>
  turnOf({ prospect: { state: "open", remind_on: null, ...more }, letters, clip }, TODAY);
/** Asked in the morning of its day, and sent an hour later when it was. */
const letter = (status: "waiting" | "writing" | "ready" | "failed", sent = false, day = sent ? 26 : 27) => ({
  status,
  asked_at: `2026-12-${day}T09:00:00Z`,
  sent_at: sent ? `2026-12-${day}T10:00:00Z` : null,
});

test("whose turn it is, from the first link to the answer", () => {
  assert.equal(standing({}, [], false), "ask");
  assert.equal(standing(), "ask");
  assert.equal(standing({}, [letter("waiting")], false), "making");
  assert.equal(standing({}, [letter("writing")]), "making");
  assert.equal(standing({}, [letter("ready")]), "send");
  assert.equal(standing({ state: "sent" }, [letter("ready", true)]), "waiting");
  assert.equal(standing({ state: "sent", remind_on: "2026-12-30" }, [letter("ready", true)]), "waiting");
  assert.equal(standing({ state: "sent", remind_on: TODAY }, [letter("ready", true)]), "remind");
  assert.equal(standing({ state: "yes" }, [letter("ready", true), letter("ready")]), "send");
  assert.equal(standing({ state: "yes" }, [letter("ready", true, 25), letter("ready", true)]), "yes");
  assert.equal(standing({ state: "no" }, [letter("ready")]), "no");
});

test("what was written before the last departure is not to be sent any more", () => {
  const [first, better, next] = [letter("ready", false, 24), letter("ready", true, 25), letter("ready", false, 27)];
  assert.deepEqual(draftsOf([first, { ...better, sent_at: null }]), [first, { ...better, sent_at: null }]);
  assert.deepEqual(draftsOf([first, better]), []);
  assert.deepEqual(draftsOf([first, better, next]), [next]);
  assert.equal(standing({ state: "sent" }, [first, better]), "waiting");
});

test("a day starts with what waits for the account", () => {
  const people = (["waiting", "send", "no", "remind", "send"] as const).map((turn, at) => ({ turn, at }));
  assert.deepEqual(
    byTurn(people).map((group) => [group.turn, group.people.map((one) => one.at)]),
    [["send", [1, 4]], ["remind", [3]], ["waiting", [0]], ["no", [2]]],
  );
});

test("what will not come alone is said, and what is written stays there to be sent", () => {
  assert.equal(standing({}, [], null), "stopped");
  assert.equal(standing({}, [letter("waiting")], null), "stopped");
  assert.equal(standing({}, [letter("failed")]), "stopped");
  // The clip was deleted since: the message is still there, and so is whoever received it.
  assert.equal(standing({}, [letter("ready")], null), "send");
  assert.equal(standing({ state: "sent" }, [letter("ready", true)], null), "waiting");
});

test("the clip leaves with the message where a stranger can send one", () => {
  assert.equal(clipGoesAlong("instagram", "first"), false);
  assert.equal(clipGoesAlong("discord", "first"), true);
  assert.equal(clipGoesAlong("instagram", "clip"), true);
  assert.equal(clipGoesAlong("discord", "reply"), false);
});

test("a yes brings what they have not seen", () => {
  assert.equal(afterYes({ kind: "first", network: "instagram" }, 1), "clip");
  assert.equal(afterYes({ kind: "first", network: "discord" }, 2), "clip");
  assert.equal(afterYes({ kind: "first", network: "discord" }, 1), "reply");
  assert.equal(afterYes({ kind: "clip", network: "instagram" }, 2), "reply");
  assert.equal(afterYes({ kind: "again", network: "email" }, 2), "reply");
});

test("the day is the one of the zone, on both sides of midnight", () => {
  const late = new Date("2026-12-28T23:30:00Z");
  assert.equal(dayIn(late, "Europe/Paris"), "2026-12-29");
  assert.equal(dayIn(late, "UTC"), "2026-12-28");
});

test("a profile is recognised as it is pasted", () => {
  const seen = {
    "instagram.com/nolwa.live/": "instagram",
    "https://www.tiktok.com/@nolwa?lang=fr": "tiktok",
    "https://fr.linkedin.com/in/helene-vasseur": "linkedin",
    "twitter.com/nolwa": "x",
    "https://www.twitch.tv/nolwa": "other",
    "https://www.youtube.com/@nolwa": "email",
    "nolwa@example.com": "email",
    nolwa: null,
    "instagram.com": null,
    "mon profil instagram.com/nolwa": null,
  } as const;
  for (const [said, network] of Object.entries(seen)) assert.equal(networkOf(said), network, said);
});

test("the part of an address somebody recognises", () => {
  assert.equal(handleOf("https://tiktok.com/@nolwa.live"), "@nolwa.live");
  assert.equal(handleOf("https://instagram.com/nolwa"), "@nolwa");
  assert.equal(handleOf("https://twitch.tv/nolwa_live"), "nolwa_live");
  assert.equal(handleOf("https://linkedin.com/in/h%C3%A9l%C3%A8ne"), "hélène");
  assert.equal(handleOf("nolwa@example.com"), "nolwa@example.com");
});

test("the button opens the place where the message is sent", () => {
  const said = { text: "Salut Nolwa,\n\nton facteur & sa blague", subject: "ton facteur, à 1:12:40" };
  const road = (profile: string, network: Parameters<typeof roadTo>[1], address = "") =>
    roadTo({ profile, address }, network, said);
  assert.deepEqual(road("https://tiktok.com/@nolwa", "tiktok"), { href: "https://tiktok.com/@nolwa", place: "profile" });
  assert.equal(road("https://tiktok.com/@nolwa", "instagram").place, "inbox");
  assert.equal(road("https://twitch.tv/nolwa", "other").href, "https://twitch.tv/nolwa");
  assert.equal(road("nolwa@example.com", "other").href, null);
  // On YouTube nobody can be written to: the address is looked for once, then kept.
  assert.deepEqual(road("https://youtube.com/@nolwa", "email"), {
    href: "https://youtube.com/@nolwa/about",
    place: "address",
  });
  for (const mail of [
    road("nolwa@example.com", "email"),
    road("https://youtube.com/@nolwa", "email", "nolwa@example.com"),
  ]) {
    assert.equal(mail.place, "mail");
    const url = new URL(mail.href!);
    assert.equal(url.pathname, "nolwa@example.com");
    assert.equal(url.searchParams.get("subject"), said.subject);
    assert.equal(url.searchParams.get("body"), said.text.replaceAll("\n", "\r\n"));
  }
  // Nothing typed as an address can add a recipient or a field of its own.
  assert.equal(isEmail("a@example.com?bcc=b@example.com"), false);
  assert.doesNotMatch(road("https://youtube.com/@nolwa", "email", "a@example.com?bcc=b@example.com").href!, /\?bcc=/);
});

test("the minutes and the places to fill are found in a message", () => {
  assert.deepEqual(minutesIn("à 7:33, puis 1:12:40 et encore 7:33, en 34 secondes"), [
    { said: "7:33", seconds: 453 },
    { said: "1:12:40", seconds: 4360 },
  ]);
  assert.deepEqual(holesIn("C'est [ton prix] par mois [x]"), [{ said: "[ton prix]", at: 6 }]);
});

test("a notification is cut between two words", () => {
  assert.equal(noticeOf("Salut  Nolwa,\n\nça va ?"), "Salut Nolwa, ça va ?");
  const long = "à 18:52 ton chat vote la frange à 71 % et tu attrapes les ciseaux, puis ta mère appelle le studio";
  assert.equal(noticeOf(long), "à 18:52 ton chat vote la frange à 71 % et tu attrapes les ciseaux, puis ta mère appelle…");
});

test("two links pasted at once find their own field", () => {
  const isVideo = (link: string) => youtubeId(link) !== null;
  const video = "https://youtu.be/aaaaaaaaaaa";
  assert.deepEqual(sortLinks(`instagram.com/nolwa et ${video}.`, isVideo), { profile: "instagram.com/nolwa", video });
  assert.deepEqual(sortLinks(video, isVideo), { video });
  assert.deepEqual(sortLinks("rien", isVideo), {});
});

test("a message is read whatever is missing in it", () => {
  const row = readLetter({ letters: [{ text: " Un. ", sent: true }, { subject: "x" }, null, "deux"] });
  assert.deepEqual(row.letters, [{ text: "Un.", subject: "", edited: false, sent: true }]);
  assert.deepEqual(readLetter({ letters: null }).letters, []);
});
