import assert from "node:assert/strict";
import { mock, test } from "node:test";
import { createTranslator } from "./i18n/translate";
import { fr } from "./i18n/messages/fr";

mock.module("@/lib/supabase/browser", {
  namedExports: { createSupabaseBrowserClient: () => ({}) },
});
const { ApiError } = await import("./api");
const { describeApiError } = await import("./api-errors");

const t = createTranslator("fr", fr);
const refused = (status: number, code: string, detail: object = {}) =>
  describeApiError(new ApiError(code, status, code, { detail: { code, ...detail } }), t, { locale: "fr" });

test("when the free trials of the day are taken, the person knows when a place opens and what else to do", () => {
  const answer = refused(429, "trials_full", { retry_at: "2026-12-28T13:20:05+00:00" });
  assert.match(answer.message, /^Les essais gratuits du jour sont tous pris\. Une place se libère le 28 déc\. 2026/);
  assert.equal(answer.plans, true);
  assert.equal(answer.paywall, undefined);
});

test("closed trials promise no hour, and no plan that may not be on sale", () => {
  assert.equal(
    refused(429, "trials_full").message,
    "Les essais gratuits sont fermés pour le moment. Ton clip gratuit reste à toi, reviens bientôt.",
  );
});

test("a payment that is not open yet is not called a breakdown", () => {
  assert.deepEqual(refused(422, "billing_unavailable"), { message: "Ce plan n'est pas encore disponible." });
  assert.deepEqual(refused(502, "billing_provider_unavailable"), {
    message: "Le paiement est momentanément indisponible. Réessaie dans quelques minutes.",
  });
});

test("too many requests in a row still ask to slow down", () => {
  assert.deepEqual(refused(429, "rate_limit_exceeded"), {
    message: "Trop de tentatives d'affilée. Réessaie un peu plus tard.",
  });
});
