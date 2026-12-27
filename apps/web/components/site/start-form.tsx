"use client";

// The first gesture of a visitor: paste a link. Field and button in one shape, after @bollard/url-input and
// @coss/p-input-10. Without JavaScript it is a plain form, and the sign-in page reads the link itself.

import { CircleAlertIcon, LinkIcon } from "lucide-react";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import * as React from "react";

import { VideoThumb } from "@/components/workspace/thumb";
import type landing from "@/content/landing.fr.json";
import { isTwitch, linksIn, pastedVideo, withScheme } from "@/lib/workspace/links";
import { youtubeId } from "@/lib/workspace/video";

import s from "./start-form.module.css";

export type StartCopy = (typeof landing)["start"];

export function StartForm({ copy, onFilm = false }: { copy: StartCopy; onFilm?: boolean }) {
  const router = useRouter();
  const [leaving, leave] = React.useTransition();
  const [link, setLink] = React.useState("");
  const [problem, setProblem] = React.useState<string | null>(null);
  const field = React.useRef<HTMLInputElement>(null);
  const id = React.useId();

  React.useEffect(() => {
    // Pasted while the page was still loading: the link is in the field, not in the state.
    if (field.current?.value) setLink(field.current.value);
  }, []);

  function change(value: string) {
    setLink(value);
    setProblem(null);
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const video = pastedVideo(link);
    if (link.trim() && !video) {
      setProblem(isTwitch(link) ? copy.twitch : copy.wrong);
      field.current?.focus();
      return;
    }
    // Nothing pasted yet: the app asks for the link again, a click is never lost.
    leave(() => router.push((video ? `/login?video=${video}` : "/login?next=/app") as Route));
  }

  return (
    <form
      action="/login"
      className={s.start}
      data-start=""
      data-on-film={onFilm ? "" : undefined}
      noValidate
      onSubmit={submit}
    >
      <div className={s.labels}>
        <label htmlFor={`${id}-link`}>{copy.label}</label>
        <span id={`${id}-longest`}>{copy.longest}</span>
      </div>
      <div className={s.shape} data-wrong={problem ? "" : undefined}>
        <div className={s.field}>
          {/* The still says at once that it is the right video. */}
          {youtubeId(withScheme(link)) ? (
            <VideoThumb source={withScheme(link)} className="w-16" />
          ) : (
            <LinkIcon className={s.icon} aria-hidden="true" />
          )}
          <input
            ref={field}
            id={`${id}-link`}
            name="video"
            inputMode="url"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            placeholder={copy.placeholder}
            value={link}
            aria-invalid={problem ? true : undefined}
            aria-describedby={`${problem ? `${id}-problem ` : ""}${id}-longest ${id}-offer`}
            onFocus={() => router.prefetch("/login")}
            onChange={(event) => change(event.target.value)}
            // uikit-disable paste-blocked: nothing is refused, the link is taken out of the sentence it came in
            onPaste={(event) => {
              const [pasted] = linksIn(event.clipboardData.getData("text"));
              if (!pasted) return;
              event.preventDefault();
              change(pasted);
            }}
          />
        </div>
        <button type="submit" className={s.send} aria-disabled={leaving || undefined}>
          {copy.button}
        </button>
      </div>
      {problem ? (
        <p id={`${id}-problem`} role="alert" className={s.problem}>
          <CircleAlertIcon aria-hidden="true" />
          {problem}
        </p>
      ) : null}
      <p id={`${id}-offer`} className={s.offer}>
        <strong>{copy.offer}</strong> {copy.terms}
      </p>
    </form>
  );
}
