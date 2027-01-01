import assert from "node:assert/strict";
import { test } from "node:test";
import { plain, typeset } from "./typeset";

test("nothing starts a line alone in French", () => {
  assert.equal(typeset("Il dit « non » : pourquoi ?"), "Il dit «\u00a0non\u00a0»\u00a0: pourquoi\u00a0?");
  assert.equal(typeset("Entre 40 000 et 1 250 000 €"), "Entre 40\u00a0000 et 1\u00a0250\u00a0000\u00a0€");
});

test("what is copied has ordinary spaces again", () => {
  const said = "« Franchement, courage. » Tu le veux ? 1 400 €";
  assert.equal(plain(typeset(said)), said);
});

test("a text with nothing to bind stays as it is", () => {
  assert.equal(typeset("Saison 7, en 2025, 12 clips"), "Saison 7, en 2025, 12 clips");
});
