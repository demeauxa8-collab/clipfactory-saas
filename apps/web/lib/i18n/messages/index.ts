import { fillCopy } from "@/content/fill";
import { LIVE } from "@/content/launch";
import type { Locale } from "../config";
import type { Messages } from "../translate";
import { en } from "./en";
import { fr } from "./fr";

// The app says what the site says: a sentence between {{#name}} and {{/name}} is there
// only while its line of content/launch.ts is true.
export const messages: Record<Locale, Messages> = { fr: fillCopy(fr, LIVE), en: fillCopy(en, LIVE) };
