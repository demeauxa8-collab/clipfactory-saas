"use client";

import * as React from "react";
import { ExternalLinkIcon } from "lucide-react";
import { EditForm, EditInPlace, type CloseEdit } from "@/components/workspace/edit-in-place";
import { Badge, Disclosure } from "@/components/workspace/parts";
import { EditableLines, useEditableLines } from "@/components/workspace/ui/editable-lines";
import { Input, Textarea } from "@/components/workspace/ui/input";
import { Segmented } from "@/components/workspace/ui/segmented";
import type { SaveDossier } from "@/components/workspace/use-dossier";
import { useI18n } from "@/lib/i18n/client";
import { typeset } from "@/lib/typeset";
import {
  LIMITS,
  sendPeople,
  siteOf,
  type Dossier,
  type DossierFact,
  type DossierPerson,
  type PersonRole,
} from "@/lib/workspace/dossier";

const ROLES: readonly PersonRole[] = ["guest", "host", "other"];

/** One person of the video: who they are and what is known of them. */
export function DossierPersonRow({ dossier, person, save }: { dossier: Dossier; person: DossierPerson; save: SaveDossier }) {
  const { t } = useI18n();
  return (
    <EditInPlace
      label={t("ws.dossier.correct", { what: person.name })}
      heading={
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[14px]">
          <span className="font-medium [overflow-wrap:anywhere]">{person.name}</span>
          {person.role === "other" ? null : (
            <span className="text-muted-foreground">{t(`ws.dossier.roles.${person.role}`)}</span>
          )}
          {dossier.stars.includes(person.name) ? <Badge tone="active">{t("ws.dossier.star")}</Badge> : null}
        </p>
      }
      form={(close) => <PersonForm dossier={dossier} person={person} save={save} onClose={close} />}
    >
      {person.known_for ? (
        <p className="text-[14px] leading-snug text-muted-foreground [overflow-wrap:anywhere]">{typeset(person.known_for)}</p>
      ) : null}
      {person.facts.length > 0 ? (
        <Disclosure label={t("ws.dossier.facts", { count: person.facts.length })}>
          <DossierFacts facts={person.facts} />
        </Disclosure>
      ) : null}
    </EditInPlace>
  );
}

/** Somebody of the video, or somebody new when `person` is left out. */
export function PersonForm({
  dossier,
  person,
  save,
  onClose,
}: {
  dossier: Dossier;
  person?: DossierPerson;
  save: SaveDossier;
  onClose: CloseEdit;
}) {
  const { t } = useI18n();
  const id = React.useId();
  const [name, setName] = React.useState(person?.name ?? "");
  const [role, setRole] = React.useState<PersonRole>(person?.role ?? "guest");
  const [knownFor, setKnownFor] = React.useState(person?.known_for ?? "");
  const [starred, setStarred] = React.useState(person ? dossier.stars.includes(person.name) : false);
  const facts = useEditableLines(person?.facts.map((fact) => fact.says) ?? [], LIMITS.facts);

  const others = dossier.people.filter((other) => other !== person);
  const otherStars = dossier.stars.filter((star) => star !== person?.name);
  const full = otherStars.length >= LIMITS.stars;

  return (
    <EditForm
      onClose={onClose}
      check={() => {
        if (!name.trim()) return t("ws.dossier.nameMissing");
        return others.some((other) => other.name === name.trim()) ? t("ws.dossier.nameTwice") : null;
      }}
      onSave={() => {
        const edited: DossierPerson = {
          name: name.trim(),
          role,
          voice: person?.voice ?? "",
          known_for: oneLine(knownFor),
          facts: facts.withDraft.map((says) => ({ says, source: "owner" })),
        };
        const people = person ? dossier.people.map((other) => (other === person ? edited : other)) : [...others, edited];
        return save({
          people: sendPeople(people),
          // In the order of the list: the first one leads.
          stars: people
            .map((other) => other.name)
            .filter((other) => (other === edited.name ? starred : otherStars.includes(other))),
        });
      }}
      remove={
        person
          ? { label: t("ws.dossier.remove"), run: () => save({ people: sendPeople(others), stars: otherStars }) }
          : undefined
      }
    >
      <div>
        <label htmlFor={`${id}-name`} className="mb-1.5 block text-[14px] font-medium">
          {t("ws.dossier.name")}
        </label>
        <Input
          id={`${id}-name`}
          value={name}
          maxLength={LIMITS.name}
          autoComplete="off"
          onChange={(event) => setName(event.target.value)}
        />
      </div>
      <Segmented
        legend={t("ws.dossier.role")}
        name={`${id}-role`}
        options={ROLES.map((value) => ({ value, label: t(`ws.dossier.roles.${value}`) }))}
        value={role}
        onChange={setRole}
      />
      <div>
        <label htmlFor={`${id}-known`} className="mb-1.5 block text-[14px] font-medium">
          {t("ws.dossier.knownFor")}
        </label>
        <Textarea
          id={`${id}-known`}
          value={knownFor}
          maxLength={LIMITS.knownFor}
          autoComplete="off"
          onChange={(event) => setKnownFor(event.target.value)}
        />
      </div>
      <label className="flex items-start gap-2.5 text-[14px] leading-snug has-disabled:text-muted-foreground max-md:py-1">
        <input
          type="checkbox"
          checked={starred}
          disabled={full && !starred}
          onChange={(event) => setStarred(event.target.checked)}
          className="mt-0.5 size-4 shrink-0 accent-primary outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-surface"
        />
        <span>
          {t("ws.dossier.starLabel")}
          {full && !starred ? <span className="block text-[13px]">{t("ws.dossier.starFull")}</span> : null}
        </span>
      </label>
      <div>
        <p className="text-[14px] font-medium">{t("ws.dossier.factsLabel")}</p>
        <p className="mb-2 text-[13px] leading-relaxed text-muted-foreground">{t("ws.dossier.factsHelp")}</p>
        <EditableLines
          id={`${id}-fact`}
          state={facts}
          maxLength={LIMITS.line}
          addLabel={t("ws.dossier.addFact")}
          removeLabel={t("ws.dossier.dropFact")}
          fullLabel={t("ws.dossier.full", { count: LIMITS.facts })}
        />
      </div>
    </EditForm>
  );
}

export const oneLine = (value: string) => value.replace(/\s+/g, " ").trim();

const OWN_SOURCES = ["video", "page", "owner"] as const;

/** What was found, each line with where it comes from. */
export function DossierFacts({ facts }: { facts: DossierFact[] }) {
  const { t } = useI18n();
  return (
    <ul className="space-y-2.5 py-1">
      {facts.map((fact) => {
        const site = siteOf(fact.source);
        const own = OWN_SOURCES.find((source) => source === fact.source);
        return (
          <li key={fact.says} className="text-[14px] leading-snug [overflow-wrap:anywhere]">
            {typeset(fact.says)}
            {site ? (
              <a
                href={fact.source}
                target="_blank"
                rel="noreferrer nofollow"
                className="mt-0.5 flex w-fit items-center gap-1 rounded-sm text-[13px] text-muted-foreground outline-none hover:text-foreground hover:underline hover:underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring max-md:min-h-11"
              >
                {site}
                <ExternalLinkIcon aria-hidden="true" className="size-3" />
              </a>
            ) : own ? (
              <span className="mt-0.5 block text-[13px] text-muted-foreground">{t(`ws.dossier.sources.${own}`)}</span>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}
