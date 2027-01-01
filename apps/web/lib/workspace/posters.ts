import useSWR from "swr";
import { apiFetch } from "@/lib/api";

const HALF_HOUR_MS = 30 * 60 * 1000;

/** The still of the version in use, and the one of the other version when there are two. */
export type Stills = { shown: string | null; other: string | null };

type Posters = { posters: Array<{ clip_id: string; poster_url: string | null; other_url: string | null }> };

/** A clip, and the version of it in use: choosing the other one changes the still that stands for it. */
type Used = { id: string; chosen_version: number | null };

/**
 * The stills of each clip. The links are signed by the API for an hour, so they
 * arrive after the list; a clip made before posters existed has none, and a
 * failure only leaves the pictures out.
 */
export function usePosters(clips: Used[]): Map<string, Stills> {
  const query = clips.map(({ id }) => `ids=${id}`).join("&");
  const used = clips.map(({ chosen_version }) => chosen_version ?? 1).join();
  const { data } = useSWR(
    query ? [`/clips/posters?${query}`, used] : null,
    async ([path]) => {
      const { posters } = await apiFetch<Posters>(path);
      return new Map(
        posters.map(({ clip_id, poster_url, other_url }) => [clip_id, { shown: poster_url, other: other_url }]),
      );
    },
    {
      revalidateOnFocus: false,
      revalidateOnReconnect: false,
      dedupingInterval: HALF_HOUR_MS,
      refreshInterval: HALF_HOUR_MS,
      // One picture changes: the others stay on screen while it comes.
      keepPreviousData: true,
    },
  );
  return data ?? NONE;
}

const NONE = new Map<string, Stills>();
