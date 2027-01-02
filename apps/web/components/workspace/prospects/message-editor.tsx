"use client";

import * as React from "react";
import { CheckIcon, LoaderCircleIcon, PenLineIcon } from "lucide-react";
import { BUBBLE, OURS, WithHoles } from "@/components/workspace/prospects/their-phone";
import { apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { plain, typeset } from "@/lib/typeset";
import { cn } from "@/lib/utils";
import type { Letter, Writing } from "@/lib/workspace/prospects";

/** After the last key: long enough to finish a word, short enough to be saved before leaving. */
const SAVE_AFTER_MS = 700;

type Words = Pick<Writing, "text" | "subject">;
/** What became of the last words typed. */
export type Kept = "saving" | "saved" | DescribedError | null;

/**
 * The writings of a message, corrected in place. What is typed is kept by itself; a save that
 * fails keeps it on the page, says why, and is tried again with the next one. They are read
 * typeset, and kept as a keyboard types them.
 */
export function useDrafts(letter: Letter) {
  const { t } = useI18n();
  const [drafts, setDrafts] = React.useState<Writing[]>(() =>
    letter.letters.map((one) => ({ ...one, text: typeset(one.text), subject: typeset(one.subject) })),
  );
  const [state, setState] = React.useState<Kept>(null);
  const unsaved = React.useRef(new Map<number, Words>());
  const timer = React.useRef<ReturnType<typeof setTimeout>>(undefined);

  const saving = React.useRef<Promise<DescribedError | null>>(Promise.resolve(null));

  const keep = React.useCallback(async (): Promise<DescribedError | null> => {
    if (unsaved.current.size === 0) return null;
    setState("saving");
    try {
      for (const [at, words] of unsaved.current) {
        await apiFetch(`/prospects/letters/${letter.id}`, { method: "PATCH", json: { at, ...words } });
        // Typed again meanwhile: the newer words wait for their own turn.
        if (unsaved.current.get(at) === words) unsaved.current.delete(at);
      }
      setState("saved");
      return null;
    } catch (caught) {
      const problem = describeApiError(caught, t);
      setState(problem);
      return problem;
    }
  }, [letter.id, t]);

  /** Null once everything typed is kept, else what stopped it. One after the other: the words typed last are
   * the last ones written, however long the save before them takes. */
  const save = React.useCallback(() => {
    clearTimeout(timer.current);
    return (saving.current = saving.current.then(keep));
  }, [keep]);

  // Leaving for the next person in the middle of a word keeps it too.
  React.useEffect(() => () => void save(), [save]);

  function change(at: number, words: Partial<Words>) {
    const next = { ...drafts[at]!, ...words };
    setDrafts(drafts.map((draft, index) => (index === at ? next : draft)));
    setState(null);
    clearTimeout(timer.current);
    // An emptied message is not one: the last words that were kept stay.
    if (!next.text.trim()) return void unsaved.current.delete(at);
    unsaved.current.set(at, { text: plain(next.text), subject: plain(next.subject) });
    timer.current = setTimeout(() => void save(), SAVE_AFTER_MS);
  }

  return { drafts, state, change, save };
}

/** The bubble itself is the field: as tall as what it says, in every browser. */
export function MessageEditor({
  id,
  writing,
  mail,
  wrong,
  onChange,
  onLeave,
}: {
  id: string;
  writing: Writing;
  /** An e-mail has a subject. */
  mail: boolean;
  wrong: boolean;
  onChange: (words: Partial<Words>) => void;
  onLeave: () => void;
}) {
  const { t } = useI18n();
  return (
    <div
      className={cn(
        "w-full rounded-lg transition-shadow duration-150 focus-within:ring-2 focus-within:ring-ring hover:ring-1 hover:ring-input focus-within:hover:ring-2 focus-within:hover:ring-ring",
        OURS,
      )}
    >
      {mail ? (
        <div className="flex items-baseline gap-2 border-b border-border px-4 pt-2.5 pb-2">
          <label htmlFor={`${id}-subject`} className="text-[13px] text-muted-foreground">
            {t("ws.prospects.message.subject")}
          </label>
          <input
            id={`${id}-subject`}
            value={writing.subject}
            maxLength={200}
            onChange={(event) => onChange({ subject: event.target.value })}
            onBlur={onLeave}
            // uikit-disable outline-none: the bubble around it takes the focus ring
            className="min-w-0 flex-1 bg-transparent text-[15px] font-semibold outline-none max-md:text-[16px]"
          />
        </div>
      ) : null}
      {/* The same words under the field give it its height, and show what is left to fill. */}
      <div className="grid">
        <div aria-hidden="true" className={cn(BUBBLE, "text-transparent select-none [grid-area:1/1] max-md:text-[16px]")}>
          <WithHoles text={writing.text} />
          {"\u200b"}
        </div>
        <textarea
          id={id}
          aria-label={t("ws.prospects.message.label")}
          aria-invalid={wrong || undefined}
          value={writing.text}
          maxLength={3000}
          rows={1}
          onChange={(event) => onChange({ text: event.target.value })}
          onBlur={onLeave}
          className={cn(
            BUBBLE,
            // uikit-disable outline-none: the bubble around it takes the focus ring
            "relative size-full resize-none overflow-hidden bg-transparent outline-none [grid-area:1/1] max-md:text-[16px]",
          )}
        />
      </div>
    </div>
  );
}

/** Puts the cursor in the message, and says there what became of the last words typed. */
export function CorrectMessage({ id, state }: { id: string; state: Kept }) {
  const { t } = useI18n();
  const Icon = state === "saving" ? LoaderCircleIcon : state === "saved" ? CheckIcon : PenLineIcon;
  function correct() {
    const field = document.getElementById(id) as HTMLTextAreaElement;
    field.focus();
    field.setSelectionRange(field.value.length, field.value.length);
  }
  return (
    <button
      type="button"
      onClick={correct}
      className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-sm px-1.5 text-[13px] font-medium outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring max-md:h-11"
    >
      <Icon
        aria-hidden="true"
        className={cn(
          "size-3.5",
          state === "saving" && "animate-spin motion-reduce:animate-none",
          state === "saved" && "text-ok",
        )}
      />
      <span role="status">
        {t(state === "saving" || state === "saved" ? `ws.edit.${state}` : "ws.prospects.message.correct")}
      </span>
    </button>
  );
}
