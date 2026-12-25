/** How the words are written on the clips of a video: the names the API takes. */
export const LOOKS = ["brut", "etiquettes", "surligne"] as const;
export type Look = (typeof LOOKS)[number];
