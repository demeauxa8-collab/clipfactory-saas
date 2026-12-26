// What one video costs with a tool billed by the minute, and with one billed by the clip.

import type { Given } from "@/content/article";

/** A month of a tool: what it costs, and how much of its unit it includes. */
export type Month = { price: number; units: number };

/** What `used` units of a month cost. */
export const costOf = (month: Month, used: number) => (month.price / month.units) * used;

/** Minutes of video per delivered clip where both tools cost the same. Longer: the clip is cheaper. */
export const crossing = (minutes: Month, clips: Month) => costOf(clips, 1) / costOf(minutes, 1);

/** How many clips a video of this length gives, by the tool's own table. */
export const given = (table: Given[], minutes: number) => table.find((row) => minutes <= row.to) ?? table.at(-1)!;

/** The videos of the calculator. Past the longest one a plan accepts, the comparison would not be real. */
export const VIDEO = { min: 5, step: 5, longest: 30 };
