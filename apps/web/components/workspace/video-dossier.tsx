"use client";

import * as React from "react";
import { PlusIcon } from "lucide-react";
import { DossierFacts, DossierPersonRow, oneLine, PersonForm } from "@/components/workspace/dossier-person";
import { EditForm, EditInPlace, type CloseEdit } from "@/components/workspace/edit-in-place";
import { Disclosure } from "@/components/workspace/parts";
import { Button } from "@/components/workspace/ui/button";
import { EditableLines, useEditableLines } from "@/components/workspace/ui/editable-lines";
import { Textarea } from "@/components/workspace/ui/input";
import { useDossier, type SaveDossier } from "@/components/workspace/use-dossier";
import type { DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { typeset } from "@/lib/typeset";
import { LIMITS, type Dossier } from "@/lib/workspace/dossier";

/** Lines shown before "see the others": the rest is one press away. */
const LINES_SHOWN = 3;

/** What the editor read before choosing the moments: who is there, for whom, what to leave out. */
export function VideoDossier({ videoId, found }: { videoId: string; found: Dossier }) {
  const { t } = useI18n();
  const { dossier, save } = useDossier(videoId, found);
  return (
    <section aria-labelledby="dossier">
      <h2 id="dossier" className="text-[17px] leading-tight font-semibold tracking-[-0.01em]">
        {t("ws.dossier.title")}
      </h2>
      <p className="mt-1.5 text-[14px] leading-relaxed text-muted-foreground">{t("ws.dossier.lead")}</p>

      <div className="mt-4 divide-y divide-border border-t border-border [&>*]:py-4">
        <div>
          <Title>{t("ws.dossier.people")}</Title>
          {dossier.people.length > 0 ? (
            <ul className="mt-1 space-y-3">
              {dossier.people.map((person) => (
                <li key={person.name}>
                  <DossierPersonRow dossier={dossier} person={person} save={save} />
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-[14px] text-muted-foreground">{t("ws.dossier.nobody")}</p>
          )}
          {dossier.people.length < LIMITS.people ? <AddPerson dossier={dossier} save={save} /> : null}
        </div>

        <EditInPlace
          label={t("ws.dossier.correct", { what: t("ws.dossier.audience") })}
          heading={<Title>{t("ws.dossier.audience")}</Title>}
          form={(close) => (
            <TextForm
              label={t("ws.dossier.audience")}
              value={dossier.audience}
              maxLength={LIMITS.audience}
              onSave={(value) => save({ audience: oneLine(value) })}
              onClose={close}
            />
          )}
        >
          <Read>{dossier.audience}</Read>
        </EditInPlace>

        <Disclosure label={t("ws.dossier.rest")}>
          <div className="mt-3 divide-y divide-border border-t border-border [&>*]:py-4 [&>:last-child]:pb-0">
            <EditInPlace
              label={t("ws.dossier.correct", { what: t("ws.dossier.avoid") })}
              heading={<Title>{t("ws.dossier.avoid")}</Title>}
              form={(close) => <AvoidForm lines={dossier.avoid} save={save} onClose={close} />}
            >
              <Lines lines={dossier.avoid} />
            </EditInPlace>

            <EditInPlace
              label={t("ws.dossier.correct", { what: t("ws.dossier.words") })}
              heading={<Title>{t("ws.dossier.words")}</Title>}
              form={(close) => (
                <TextForm
                  label={t("ws.dossier.words")}
                  help={t("ws.dossier.wordsHelp")}
                  value={dossier.words.join(", ")}
                  check={(value) => {
                    const words = splitWords(value);
                    if (words.length > LIMITS.words) return t("ws.dossier.tooManyWords", { count: LIMITS.words });
                    return words.some((word) => word.length > LIMITS.word)
                      ? t("ws.dossier.wordTooLong", { count: LIMITS.word })
                      : null;
                  }}
                  onSave={(value) => save({ words: splitWords(value) })}
                  onClose={close}
                />
              )}
            >
              <Read>{dossier.words.join(", ")}</Read>
            </EditInPlace>

            {dossier.works.length > 0 ? (
              <div>
                <Title>{t("ws.dossier.works")}</Title>
                <DossierFacts facts={dossier.works} />
              </div>
            ) : null}
          </div>
        </Disclosure>
      </div>
    </section>
  );
}

const splitWords = (value: string) => [...new Set(value.split(/[,\n]/).map(oneLine).filter(Boolean))];

const Title = ({ children }: { children: React.ReactNode }) => (
  <h3 className="text-[14px] leading-5 font-semibold">{children}</h3>
);

function Read({ children }: { children: string }) {
  const { t } = useI18n();
  return (
    <p className={`text-[14px] leading-relaxed [overflow-wrap:anywhere] ${children ? "" : "text-muted-foreground"}`}>
      {children ? typeset(children) : t("ws.dossier.empty")}
    </p>
  );
}

function Lines({ lines }: { lines: string[] }) {
  const { t } = useI18n();
  if (lines.length === 0) return <Read>{""}</Read>;
  // One line hidden behind a press would cost more than it saves.
  const shown = lines.length > LINES_SHOWN + 1 ? LINES_SHOWN : lines.length;
  const list = (part: string[]) => (
    <ul className="space-y-2">
      {part.map((line) => (
        <li key={line} className="text-[14px] leading-snug [overflow-wrap:anywhere]">
          {typeset(line)}
        </li>
      ))}
    </ul>
  );
  return (
    <>
      {list(lines.slice(0, shown))}
      {shown < lines.length ? (
        <Disclosure label={t("ws.dossier.more", { count: lines.length - shown })}>{list(lines.slice(shown))}</Disclosure>
      ) : null}
    </>
  );
}

function TextForm({
  label,
  help,
  value,
  maxLength,
  check,
  onSave,
  onClose,
}: {
  label: string;
  help?: string;
  value: string;
  maxLength?: number;
  check?: (value: string) => string | null;
  onSave: (value: string) => Promise<DescribedError | null>;
  onClose: CloseEdit;
}) {
  const id = React.useId();
  const [draft, setDraft] = React.useState(value);
  return (
    <EditForm check={() => check?.(draft) ?? null} onSave={() => onSave(draft)} onClose={onClose}>
      <div>
        <Textarea
          aria-label={label}
          aria-describedby={help ? id : undefined}
          value={draft}
          maxLength={maxLength}
          onChange={(event) => setDraft(event.target.value)}
        />
        {help ? (
          <p id={id} className="mt-1.5 text-[13px] text-muted-foreground">
            {help}
          </p>
        ) : null}
      </div>
    </EditForm>
  );
}

function AvoidForm({ lines, save, onClose }: { lines: string[]; save: SaveDossier; onClose: CloseEdit }) {
  const { t } = useI18n();
  const id = React.useId();
  const state = useEditableLines(lines, LIMITS.avoid);
  return (
    <EditForm onSave={() => save({ avoid: state.withDraft })} onClose={onClose}>
      <EditableLines
        id={id}
        state={state}
        maxLength={LIMITS.line}
        addLabel={t("ws.dossier.addAvoid")}
        removeLabel={t("ws.dossier.dropAvoid")}
        fullLabel={t("ws.dossier.full", { count: LIMITS.avoid })}
      />
    </EditForm>
  );
}

function AddPerson({ dossier, save }: { dossier: Dossier; save: SaveDossier }) {
  const { t } = useI18n();
  const [open, setOpen] = React.useState(false);
  const button = React.useRef<HTMLButtonElement>(null);
  if (!open)
    return (
      <Button ref={button} variant="outline" size="sm" onClick={() => setOpen(true)} className="mt-3">
        <PlusIcon aria-hidden="true" />
        {t("ws.dossier.add")}
      </Button>
    );
  return (
    <div className="mt-4 border-t border-border pt-4">
      <PersonForm
        dossier={dossier}
        save={save}
        onClose={() => {
          setOpen(false);
          requestAnimationFrame(() => button.current?.focus());
        }}
      />
    </div>
  );
}
