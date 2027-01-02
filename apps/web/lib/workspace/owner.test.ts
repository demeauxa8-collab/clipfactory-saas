import assert from "node:assert/strict";
import { test } from "node:test";
import { aboutOf, barOf, mailTo, quoted, shownOf, worstStop, type PathStep } from "./owner";

const path = (...counts: Array<[number, number]>): PathStep[] =>
  (["signed", "sent", "received", "kept", "paying"] as const).map((step, at) => ({
    step,
    people: counts[at]?.[0] ?? 0,
    stopped: counts[at]?.[1] ?? 0,
  }));

test("the place where most people stop is said, the first one when two are equal", () => {
  assert.equal(worstStop(path([12, 4], [8, 1], [7, 5], [2, 2]))?.step, "received");
  assert.equal(worstStop(path([6, 3], [3, 0], [3, 3]))?.step, "signed");
  assert.equal(worstStop(path([1, 0], [1, 0], [1, 0], [1, 0], [1, 0])), null);
  assert.equal(worstStop(path()), null);
});

test("a bar is as long as the people who came this far, its end is who went no further", () => {
  assert.deepEqual(barOf({ step: "sent", people: 8, stopped: 2 }, 16), { on: 37.5, here: 12.5 });
  assert.deepEqual(barOf({ step: "signed", people: 0, stopped: 0 }, 0), { on: 0, here: 0 });
});

test("only a number we know opens", () => {
  for (const stop of ["signed", "sent", "received", "kept", "wanting", "unpaid", "ending"]) assert.equal(shownOf(stop), stop);
  for (const other of [undefined, "", "paying", "x", ["sent", "kept"]]) assert.equal(shownOf(other), null);
});

test("an address never adds anything to the letter", () => {
  assert.equal(mailTo("iwona@example.com"), "mailto:iwona@example.com");
  assert.equal(
    mailTo("a?bcc=b@example.com", { subject: "Ta vidéo", body: "Salut,\n& toi ?" }),
    "mailto:a%3Fbcc%3Db@example.com?subject=Ta%20vid%C3%A9o&body=Salut%2C%0D%0A%26%20toi%20%3F",
  );
});

test("a letter is about the most pressing thing", () => {
  const person = { step: "sent", plan: null, paid_status: null, ending: null, wants_plan: false } as const;
  assert.equal(aboutOf(person), "sent");
  assert.equal(aboutOf({ ...person, wants_plan: true }), "wanting");
  assert.equal(aboutOf({ ...person, plan: "Pro", paid_status: "active", ending: false, wants_plan: true }), "sent");
  assert.equal(aboutOf({ ...person, plan: "Pro", paid_status: "active", ending: true }), "ending");
  assert.equal(aboutOf({ ...person, plan: "Pro", paid_status: "past_due", ending: true }), "unpaid");
  assert.equal(aboutOf({ ...person, step: "kept", plan: "Pro", paid_status: "active", ending: false }), null);
});

test("what they wrote is quoted line by line, and cut when it is long", () => {
  assert.equal(quoted("Salut\n\nÇa bloque"), "> Salut\n>\n> Ça bloque");
  assert.equal(quoted("a".repeat(900)).length, 2 + 600 + 1);
});
