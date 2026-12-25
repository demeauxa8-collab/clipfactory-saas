import type { Locale } from "../config";
import type { Messages } from "../translate";
import { en } from "./en";
import { fr } from "./fr";

export const messages: Record<Locale, Messages> = { fr, en };
