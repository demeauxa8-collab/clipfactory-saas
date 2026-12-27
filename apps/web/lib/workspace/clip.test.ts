import assert from "node:assert/strict";
import { test } from "node:test";
import { openingWords } from "./clip";

test("the first words of a clip read like a sentence, without the marks the editor writes for its judge", () => {
  assert.equal(
    openingWords("Un matin la porte était ouverte. | Ma grand-mère vivait seule."),
    "Un matin la porte était ouverte. Ma grand-mère vivait seule.",
  );
  assert.equal(openingWords("Non. (1,2 s de silence) | Jamais. | Et pourtant."), "Non. Jamais. Et pourtant.");
  assert.equal(openingWords("Il gagne (vraiment) 1,2 s de moins."), "Il gagne (vraiment) 1,2 s de moins.");
});

test("cut between two words, a clip never ends on a mark", () => {
  assert.equal(openingWords("Il a tout vendu. | Sa maison aussi", 18), "Il a tout vendu…");
  assert.equal(openingWords("Il a tout vendu."), "Il a tout vendu.");
});
