"use client";

import * as React from "react";
import { EditForm } from "@/components/workspace/edit-in-place";
import { useRefresh } from "@/components/workspace/refresh";
import { Button } from "@/components/workspace/ui/button";
import { Input } from "@/components/workspace/ui/input";
import { apiFetch } from "@/lib/api";
import { describeApiError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import {
  CORRECTIONS_MAX,
  WORD_MAX,
  edits,
  editsElsewhere,
  elsewhere,
  likelyEverywhere,
  plain,
  readWords,
  removal,
  textOf,
  withEdits,
  wordAfter,
  type Edit,
  type FilmWord,
  type FilmWords,
  type StoredWords,
} from "@/lib/workspace/words";
import { cn } from "@/lib/utils";

/** The words of every film of the video, and the one that is being corrected. */
export type Corrections = {
  films: FilmWords[];
  /** The film on screen; undefined for a clip made before its words were kept. */
  film: FilmWords | undefined;
  open: number | null;
  /** The last word that was corrected here: where it stands is said next to it. */
  last: number | null;
  pick: (word: FilmWord | null) => void;
  replay: (word: FilmWord) => void;
  send: (changes: Edit[]) => Promise<void>;
  /** Its film was made again while the page was open. */
  renewed: boolean;
};

/** Null when corrections are closed to this account. */
export function useCorrections(
  stored: StoredWords[] | null,
  clipId: string,
  version: number,
  /** Shows the picture that wears the word, or plays what leads to it. */
  look: (word: FilmWord, play: boolean) => void,
): Corrections | null {
  const refresh = useRefresh();
  const [sent, setSent] = React.useState<{ to: StoredWords[]; changes: Edit[] } | null>(null);
  const [last, setLast] = React.useState<{ version: number; word: number } | null>(null);
  const [open, setOpen] = React.useState<{ version: number; word: number } | null>(null);
  const [first] = React.useState(stored);
  const [now] = React.useState(Date.now);
  if (!stored) return null;
  // Until the page is read again, it shows what was asked.
  const rows = sent?.to === stored ? withEdits(stored, sent.changes) : stored;
  const films = rows.map((row) => readWords(row, now));
  const mine = (row: StoredWords) => row.clip_id === clipId && row.version === version;
  return {
    films,
    film: films[rows.findIndex(mine)],
    open: open?.version === version ? open.word : null,
    last: last?.version === version ? last.word : null,
    pick(word) {
      setOpen(word && { version, word: word.n });
      if (word) look(word, false);
    },
    replay: (word) => look(word, true),
    async send(changes) {
      try {
        await apiFetch("/clips/words", { method: "POST", json: { edits: changes } });
        setSent({ to: stored, changes });
        setLast(open);
      } finally {
        // Refused, it may be because the words have changed since the page was read.
        refresh();
      }
    },
    renewed: (stored.find(mine)?.renders ?? 0) > (first?.find(mine)?.renders ?? 0),
  };
}

export function CorrectionHint() {
  const { t } = useI18n();
  return <p className="text-[13px] leading-relaxed text-muted-foreground">{t("ws.words.hint")}</p>;
}

/** Where the correction of the film on screen stands, or how to begin one. */
export function CorrectionStatus({
  corrections: { film, renewed, replay },
  word,
}: {
  corrections: Corrections;
  /** The one it is about: on a phone the film is far above, and it is what one wants to see. */
  word?: FilmWord;
}) {
  const { t } = useI18n();
  const line = !film
    ? t("ws.words.before")
    : film.waiting
      ? t("ws.words.waiting")
      : film.failed
        ? t("ws.words.failed")
        : renewed
          ? t("ws.words.done")
          : film.closed === "expired"
            ? t("ws.words.expired")
            : film.closed === "ceiling"
              ? t("ws.words.ceiling", { count: CORRECTIONS_MAX })
              : t("ws.words.hint");
  return (
    <p
      role="status"
      className={cn(
        "text-[13px] leading-relaxed",
        film?.failed && !film.waiting ? "text-destructive" : film?.waiting ? "text-foreground" : "text-muted-foreground",
      )}
    >
      {line}
      {word && renewed && !film?.waiting && !film?.failed ? (
        <>
          {" "}
          <Button variant="link" className="h-auto! text-[13px]" onClick={() => replay(word)}>
            {t("ws.words.replay")}
          </Button>
        </>
      ) : null}
    </p>
  );
}

/**
 * A text of the clip, word by word. One stop for the Tab key, then the arrows go from word to word:
 * a clip says a hundred of them. The word that is picked opens its form under the text.
 */
export function Words({ words, label, corrections }: { words: FilmWord[]; label: string; corrections: Corrections }) {
  const { t } = useI18n();
  const { film, open, last, pick } = corrections;
  const shown = words.filter((word) => word.text || word.gone);
  const [stop, setStop] = React.useState<number | null>(null);
  const buttons = React.useRef(new Map<number, HTMLButtonElement>());
  const reached = shown.some((word) => word.n === stop) ? stop : shown[0]?.n;
  const picked = shown.find((word) => word.n === open);
  const corrected = words.find((word) => word.n === last);

  function onKeyDown(event: React.KeyboardEvent) {
    const from = shown.findIndex((word) => word.n === reached);
    const to = { ArrowRight: from + 1, ArrowLeft: from - 1, Home: 0, End: shown.length - 1 }[event.key];
    const next = to === undefined ? undefined : shown[to];
    if (!next) return;
    event.preventDefault();
    buttons.current.get(next.n)?.focus();
  }

  return (
    <>
      <span role="group" aria-label={label} onKeyDown={onKeyDown} className="block leading-6 max-md:leading-8">
        {shown.map((word) => (
          <React.Fragment key={word.n}>
            <button
              ref={(button) => {
                if (button) buttons.current.set(word.n, button);
                else buttons.current.delete(word.n);
              }}
              type="button"
              tabIndex={word.n === reached ? 0 : -1}
              aria-expanded={word.n === open}
              aria-label={word.gone ? t("ws.words.gone", { word: word.gone }) : undefined}
              onFocus={() => setStop(word.n)}
              onClick={() => pick(word.n === open ? null : word)}
              className={cn(
                "-mx-0.5 rounded-sm px-0.5 text-left outline-none transition-colors duration-150 [overflow-wrap:anywhere] focus-visible:ring-2 focus-visible:ring-ring hover:bg-muted",
                "aria-expanded:bg-primary-soft aria-expanded:text-primary",
                word.gone && "text-muted-foreground line-through",
                word.coming && "underline decoration-dotted underline-offset-4",
              )}
            >
              {word.gone ?? word.text}
            </button>{" "}
          </React.Fragment>
        ))}
      </span>
      {corrected ? <CorrectionStatus corrections={corrections} word={corrected} /> : null}
      {picked && film ? (
        <WordForm
          key={picked.n}
          film={film}
          word={picked}
          after={wordAfter(words, picked)}
          corrections={corrections}
          onClose={() => {
            pick(null);
            requestAnimationFrame(() => buttons.current.get(picked.n)?.focus());
          }}
        />
      ) : null}
    </>
  );
}

function WordForm({
  film,
  word,
  after,
  corrections: { films, send },
  onClose,
}: {
  film: FilmWords;
  word: FilmWord;
  /** The next one in the same sentence. */
  after: FilmWord | null;
  corrections: Corrections;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const field = React.useId();
  const place = React.useRef<HTMLDivElement>(null);
  // A long passage ends under the window: the word is picked, its buttons are to be seen.
  React.useEffect(() => place.current?.scrollIntoView({ block: "nearest" }), []);
  const was = word.gone ?? word.text;
  const [typed, setTyped] = React.useState(plain(was) || was);
  const [two, setTwo] = React.useState(false);
  const [everywhere, setEverywhere] = React.useState(() => likelyEverywhere(was));
  const taken = { film, words: two && after ? [word, after] : [word] };
  const written = plain(word.gone ?? textOf(taken.words)) || was;
  const others = word.gone ? [] : elsewhere(films, taken);

  async function run(changes: Edit[]) {
    try {
      await send(changes);
      return null;
    } catch (error) {
      return describeApiError(error, t);
    }
  }

  return (
    <div ref={place} className="mt-2 mb-3 scroll-mb-6 text-foreground max-md:scroll-mb-24">
      <EditForm
        check={() => {
          if (!typed.trim()) return t("ws.words.missing");
          if ([...typed.trim()].length > WORD_MAX) return t("ws.words.tooLong", { count: WORD_MAX });
          if (!word.gone && [written, textOf(taken.words)].includes(typed.trim())) return t("ws.words.same");
          return null;
        }}
        onSave={() =>
          run([...edits(taken, typed), ...(everywhere ? editsElsewhere(others, taken, typed) : [])])
        }
        onClose={onClose}
        remove={
          word.gone
            ? undefined
            : {
                label: t("ws.words.remove"),
                run: () => run(removal(taken)),
                className: "px-0! hover:bg-transparent hover:underline", // alone on its line, at the edge
              }
        }
      >
        <div className="space-y-1.5">
          <label htmlFor={field} className="block text-[13px] font-medium [overflow-wrap:anywhere]">
            {t("ws.words.becomes", { words: written })}
          </label>
          <Input
            id={field}
            value={typed}
            autoComplete="off"
            autoCapitalize="off"
            autoCorrect="off"
            spellCheck={false}
            enterKeyHint="done"
            onFocus={(event) => event.target.select()}
            onChange={(event) => setTyped(event.target.value)}
          />
        </div>
        {after ? (
          <Tick
            checked={two}
            onChange={(both) => {
              setTwo(both);
              // Not typed over yet: the field holds what is corrected.
              if (typed === written) setTyped(plain(textOf(both ? [word, after] : [word])));
            }}
          >
            {t("ws.words.after", { word: plain(after.text) || after.text })}
          </Tick>
        ) : null}
        {others.length > 0 ? (
          <Tick checked={everywhere} onChange={setEverywhere}>
            {t("ws.words.everywhere", { count: others.length })}
            {others.some((other) => other.film.clipId !== film.clipId) ? (
              <span className="block text-[13px] text-muted-foreground">{t("ws.words.otherClips")}</span>
            ) : null}
          </Tick>
        ) : null}
      </EditForm>
    </div>
  );
}

function Tick({
  checked,
  onChange,
  children,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  children: React.ReactNode;
}) {
  return (
    <label className="flex items-start gap-2.5 text-[14px] leading-snug max-md:py-2">
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
        className="mt-0.5 size-4 shrink-0 accent-primary outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-surface"
      />
      <span className="[overflow-wrap:anywhere]">{children}</span>
    </label>
  );
}
