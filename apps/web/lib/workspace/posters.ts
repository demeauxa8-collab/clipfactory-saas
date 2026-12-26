import useSWR from "swr";
import { apiFetch } from "@/lib/api";

const HALF_HOUR_MS = 30 * 60 * 1000;

/** The still of the version in use, and the one of the other version when there are two. */
export type Stills = { shown: string | null; other: string | null };

type Posters = { posters: Array<{ clip_id: string; poster_url: string | null; other_url: string | null }> };

/**
 * The stills of each clip. The links are signed by the API for an hour, so they
 * arrive after the list; a clip made before posters existed has none, and a
 * failure only leaves the pictures out.
 */
export function usePosters(clipIds: string[]): Map<string, Stills> {
  const query = clipIds.map((id) => `ids=${id}`).join("&");
  const { data } = useSWR(
    query ? `/clips/posters?${query}` : null,
    async (path: string) => {
      const { posters } = await apiFetch<Posters>(path);
      return new Map(
        posters.map(({ clip_id, poster_url, other_url }) => [clip_id, { shown: poster_url, other: other_url }]),
      );
    },
    { revalidateOnFocus: false, revalidateOnReconnect: false, dedupingInterval: HALF_HOUR_MS, refreshInterval: HALF_HOUR_MS },
  );
  return data ?? NONE;
}

const NONE = new Map<string, Stills>();
