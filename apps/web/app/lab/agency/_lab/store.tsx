"use client";

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { AgencyProvider, type Agency } from "@/components/agency/context";
import type { AgencyData } from "@/components/agency/todo";
import type { Campaign, Channel, Clip } from "@/components/agency/types";
import { AGENCY, SCENES, readLink, seed, type Scene } from "../_data/seed";
import { ANGLES, FORMS, LESSONS } from "../_data/sheets";

const KEY = "agency-lab";

type Saved = { scene: Scene; data: AgencyData; credits: number; channel: Channel | null };

const slug = (text: string) =>
  text
    .normalize("NFD")
    .replace(/[^\w\s-]/g, "")
    .trim()
    .toLowerCase()
    .replace(/\s+/g, "-") || "client";

/**
 * Feeds the agency screens without a server. `?scene=` picks a starting state;
 * everything after it is kept in this browser, and shared between tabs: answer
 * on the client's page in one, the to-do list of the other changes.
 */
export function LabAgency({ children }: { children: React.ReactNode }) {
  const params = useSearchParams();
  const asked = SCENES.find((scene) => scene === params.get("scene"));
  const [saved, setSaved] = React.useState<Saved>(() => fresh(asked ?? "matin"));
  const [failed, setFailed] = React.useState(asked === "erreur");
  const [hydrated, setHydrated] = React.useState(false);

  React.useEffect(() => {
    if (asked) {
      const next = fresh(asked);
      setSaved(next);
      setFailed(asked === "erreur");
      localStorage.setItem(KEY, JSON.stringify(next));
    } else {
      const text = localStorage.getItem(KEY);
      if (text) setSaved(JSON.parse(text) as Saved);
    }
    setHydrated(true);
  }, [asked]);

  React.useEffect(() => {
    const sync = (event: StorageEvent) => {
      if (event.key === KEY && event.newValue) setSaved(JSON.parse(event.newValue) as Saved);
    };
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);

  const change = React.useCallback((edit: (data: AgencyData) => AgencyData, extra: Partial<Saved> = {}) => {
    setSaved((current) => {
      const next = { ...current, ...extra, data: edit(current.data) };
      localStorage.setItem(KEY, JSON.stringify(next));
      return next;
    });
  }, []);

  const agency = React.useMemo<Agency>(() => {
    const { data } = saved;
    const set = (ids: string[], patch: Partial<Clip>) =>
      change((now) => ({
        ...now,
        clips: now.clips.map((entry) => (ids.includes(entry.id) ? { ...entry, ...patch } : entry)),
      }));
    const linkFor = (campaignId: string) => `${location.origin}/lab/review/${campaignId}`;

    return {
      ...data,
      ...AGENCY,
      credits: saved.credits,
      channel: saved.channel,
      status: saved.scene === "charge" ? "loading" : failed ? "failed" : "ready",
      base: "/lab/agency",
      reload: () => {
        setFailed(false);
        change((now) => now, { scene: "matin" });
      },
      keep: (id) => set([id], { state: "kept", past: false, reason: undefined }),
      discard: (id, reason) => set([id], { state: "discarded", reason }),
      reset: (id) => set([id], { state: "new", past: false, reason: undefined }),
      settle: (ids) => set(ids, { state: "delivered" }),
      withdraw: (id) => set([id], { state: "discarded", past: true }),
      unsettle: (ids) => set(ids, { state: "changes", past: false }),
      markFetched: (ids) => set(ids, { fetched: true }),
      share: (campaignId, clipIds) => {
        change((now) => ({
          ...now,
          links: [
            ...now.links.filter((link) => !(link.campaignId === campaignId && link.draft)),
            {
              id: `l-${campaignId}-${now.links.length}`,
              campaignId,
              clipIds,
              days: 0,
              when: "envoyés à l’instant",
              answered: false,
              draft: true,
            },
          ],
        }));
        return linkFor(campaignId);
      },
      readyAt: () => "11 h 05",
      confirm: (campaignId) => {
        const before = data;
        change((now) => {
          const own = now.clips.filter((entry) => entry.campaignId === campaignId);
          const leaving = own.filter((entry) => entry.state === "kept").map((entry) => entry.id);
          return {
            ...now,
            clips: now.clips.map((entry): Clip =>
              leaving.includes(entry.id)
                ? { ...entry, state: "sent" }
                : entry.campaignId === campaignId && entry.state === "discarded"
                  ? { ...entry, past: true }
                  : entry,
            ),
            // The new link takes over the clips still waiting behind the one before.
            links: now.links.flatMap((link) =>
              link.campaignId !== campaignId
                ? [link]
                : link.draft
                  ? [
                      {
                        ...link,
                        draft: false,
                        clipIds: [
                          ...own.filter((entry) => entry.state === "sent").map((entry) => entry.id),
                          ...leaving,
                        ],
                      },
                    ]
                  : [],
            ),
          };
        });
        return () => change(() => before);
      },
      save: async () => {
        await new Promise((resolve) => setTimeout(resolve, 900));
      },
      linkOf: (campaignId) => (data.links.some((link) => link.campaignId === campaignId) ? linkFor(campaignId) : null),
      nudged: (campaignId) => {
        const before = data;
        change((now) => ({
          ...now,
          links: now.links.map((link) =>
            link.campaignId === campaignId ? { ...link, days: 0, when: "relancé à l’instant" } : link,
          ),
        }));
        return () => change(() => before);
      },
      deliver: (campaignId) =>
        change((now) => ({
          ...now,
          clips: now.clips.map((entry) =>
            entry.campaignId === campaignId && entry.state === "approved" ? { ...entry, state: "delivered" } : entry,
          ),
        })),
      undeliver: (campaignId, clipIds) =>
        change((now) => ({
          ...now,
          clips: now.clips.map((entry) =>
            entry.campaignId === campaignId && clipIds.includes(entry.id) ? { ...entry, state: "approved" } : entry,
          ),
        })),
      launch: ({ campaignId, client, brief, sources }) => {
        const id = campaignId ?? slug(client);
        const minutes = sources.reduce((sum, source) => sum + source.minutes, 0);
        change(
          (now) => {
            const known = now.campaigns.some((entry) => entry.id === id);
            const added: Campaign = {
              id,
              client,
              name: null,
              contact: { first: client, full: client },
              brief,
              channel: sources[0]!.channel,
              activity: "à l’instant",
            };
            return {
              ...now,
              campaigns: known
                ? now.campaigns.map((entry) => (entry.id === id ? { ...entry, brief, activity: "à l’instant" } : entry))
                : [added, ...now.campaigns],
              videos: [
                ...now.videos,
                ...sources.map((source, index) => ({
                  id: `v-${id}-${now.videos.length + index}`,
                  campaignId: id,
                  title: source.title,
                  clips: 3,
                  status: "running" as const,
                  ready: "11 h 05",
                  when: "à l’instant",
                })),
              ],
            };
          },
          { credits: saved.credits - minutes },
        );
        return id;
      },
      unblock: (videoId) =>
        change((now) => ({
          ...now,
          videos: now.videos.map((video) =>
            video.id === videoId
              ? { ...video, status: "running", reason: undefined, ready: "11 h 05", when: "à l’instant" }
              : video,
          ),
        })),
      asked: (videoId) =>
        change((now) => ({
          ...now,
          videos: now.videos.map((video) =>
            video.id === videoId ? { ...video, status: "asked", when: "à l’instant" } : video,
          ),
        })),
      read: async (url) => {
        await new Promise((resolve) => setTimeout(resolve, 550));
        return readLink(url);
      },
      answer: (id, reply) =>
        change((now) => {
          const patch: Partial<Clip> = !reply
            ? { state: "sent" }
            : reply.yes
              ? { state: "approved", note: undefined }
              : { state: "changes", note: { text: reply.text, when: "à l’instant" }, fetched: false };
          const clips = now.clips.map((entry) => (entry.id === id ? { ...entry, ...patch } : entry));
          const campaignId = clips.find((entry) => entry.id === id)!.campaignId;
          return {
            ...now,
            clips,
            campaigns: now.campaigns.map((entry) =>
              entry.id === campaignId ? { ...entry, activity: "à l’instant" } : entry,
            ),
            links: now.links.map((link) =>
              link.campaignId === campaignId
                ? {
                    ...link,
                    days: 0,
                    answered: link.clipIds.every((one) => clips.find((entry) => entry.id === one)?.state !== "sent"),
                  }
                : link,
            ),
          };
        }),
      setChannel: (channel) => change((now) => now, { channel }),
      fileOf: (campaignId) =>
        LESSONS[campaignId] ? { angles: ANGLES, forms: FORMS, lessons: LESSONS[campaignId] } : null,
    };
  }, [saved, failed, change]);

  return (
    <AgencyProvider value={agency}>
      <div data-lab-ready={hydrated || undefined} className="contents">
        {children}
      </div>
    </AgencyProvider>
  );
}

function fresh(scene: Scene): Saved {
  return { scene, data: seed(scene), credits: AGENCY.credits, channel: null };
}
