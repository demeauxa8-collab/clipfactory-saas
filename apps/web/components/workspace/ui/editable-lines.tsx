"use client";

import * as React from "react";
import { XIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { Input } from "@/components/workspace/ui/input";
import { useI18n } from "@/lib/i18n/client";
import { typeset } from "@/lib/typeset";

/**
 * Sentences taken out one by one, with a field to add another. What is still in the field
 * counts when the form is saved: `withDraft` puts it in.
 */
export function useEditableLines(initial: string[], max: number) {
  const [lines, setLines] = React.useState(initial);
  const [draft, setDraft] = React.useState("");
  const added = draft.trim();
  const withDraft = added && !lines.includes(added) && lines.length < max ? [...lines, added] : lines;
  return {
    lines,
    draft,
    setDraft,
    withDraft,
    full: lines.length >= max,
    add() {
      setLines(withDraft);
      setDraft("");
    },
    remove: (line: string) => setLines((all) => all.filter((other) => other !== line)),
  };
}

export function EditableLines({
  id,
  state,
  maxLength,
  addLabel,
  removeLabel,
  fullLabel,
}: {
  id: string;
  state: ReturnType<typeof useEditableLines>;
  maxLength: number;
  addLabel: string;
  removeLabel: string;
  /** Said in place of the field once there is no room left. */
  fullLabel: string;
}) {
  const { t } = useI18n();
  const field = React.useRef<HTMLInputElement>(null);
  const list = React.useRef<HTMLUListElement>(null);
  const [removed, setRemoved] = React.useState<{ at: number } | null>(null);

  // The button that was pressed is gone: the focus goes to the line that took its place.
  React.useEffect(() => {
    if (!removed) return;
    const buttons = list.current?.querySelectorAll("button") ?? [];
    (buttons[removed.at] ?? buttons[removed.at - 1] ?? field.current)?.focus({ preventScroll: true });
  }, [removed]);

  return (
    <div>
      <ul ref={list} className="-mt-1">
        {state.lines.map((line, index) => (
          <li key={line} className="flex items-start gap-2 py-1">
            <span className="min-w-0 flex-1 py-1.5 text-[14px] leading-snug [overflow-wrap:anywhere] max-md:py-3">
              {typeset(line)}
            </span>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={`${removeLabel} (${line})`}
              title={removeLabel}
              onClick={() => {
                state.remove(line);
                setRemoved({ at: index });
              }}
              className="text-muted-foreground hover:text-foreground"
            >
              <XIcon aria-hidden="true" />
            </Button>
          </li>
        ))}
      </ul>
      {state.full ? (
        <p className="mt-2 text-[13px] text-muted-foreground">{fullLabel}</p>
      ) : (
        <div className="mt-2">
          <label htmlFor={id} className="mb-1.5 block text-[13px] text-muted-foreground">
            {addLabel}
          </label>
          <div className="flex gap-2">
            <Input
              ref={field}
              id={id}
              value={state.draft}
              maxLength={maxLength}
              autoComplete="off"
              onChange={(event) => state.setDraft(event.target.value)}
              onKeyDown={(event) => {
                // Enter adds the line; the form is saved by its button.
                if (event.key !== "Enter" || !state.draft.trim()) return;
                event.preventDefault();
                state.add();
              }}
            />
            <Button
              type="button"
              variant="outline"
              className="h-9 max-md:h-11"
              onClick={() => {
                state.add();
                field.current?.focus();
              }}
            >
              {t("ws.edit.add")}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
