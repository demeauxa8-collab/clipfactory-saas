import assert from "node:assert/strict";
import { test } from "node:test";
import { fr } from "../i18n/messages/fr";
import { createTranslator } from "../i18n/translate";
import { leaveNote, minutesSince } from "./progress";

const t = createTranslator("fr", fr);
const note = (since: number | null, writesTo: string | null, minutes: number | null = 20) =>
  leaveNote({ minutes, since, writesTo }, t);

test("whoever may leave is told where they are written to", () => {
  assert.match(note(3, "maelle@example.com"), /^Tu peux fermer la page : on t'écrit à maelle@example\.com .* 20 minutes\.$/);
  assert.doesNotMatch(note(3, null), /écrit/);
  assert.doesNotMatch(note(3, "maelle@example.com", null), /minutes/);
});

test("past the usual time the usual time is no longer said", () => {
  for (const writesTo of ["maelle@example.com", null]) {
    assert.match(note(20, writesTo), /20 minutes/);
    assert.match(note(21, writesTo), /^C'est plus long que d'habitude, mais ça avance\./);
    assert.doesNotMatch(note(21, writesTo), /minutes/);
  }
  // How long it usually takes is not known: nothing says that it is late.
  assert.doesNotMatch(note(90, null, null), /plus long/);
});

test("the time is only told when it is known", () => {
  const now = Date.parse("2026-12-28T10:06:59Z");
  assert.equal(minutesSince("2026-12-28T10:00:00Z", now), 6);
  assert.equal(minutesSince(null, now), null);
  // The clock of the computer is behind ours.
  assert.equal(minutesSince("2026-12-28T10:09:00Z", now), null);
});
