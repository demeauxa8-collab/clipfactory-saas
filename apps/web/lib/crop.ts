// What a vertical frame keeps of a wide image. Positions are shares of the width, 0 to 1.

/** Width of a 9:16 frame as tall as a 16:9 image: 31.6 % of it. */
export const KEPT = 9 / 16 / (16 / 9);

export const clampCentre = (centre: number) => Math.min(1 - KEPT / 2, Math.max(KEPT / 2, centre));
