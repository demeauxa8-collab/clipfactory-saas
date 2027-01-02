import { MailIcon } from "lucide-react";
import { FirstLines } from "@/components/workspace/owner/first-lines";
import { Badge, Section } from "@/components/workspace/parts";
import { Button } from "@/components/workspace/ui/button";
import type { Locale } from "@/lib/i18n/config";
import { formatRelative, inOneLine } from "@/lib/i18n/format";
import type { Translator } from "@/lib/i18n/translate";
import { aboutOf, mailTo, type Letter, type OwnerPerson } from "@/lib/workspace/owner";

const TRADES = new Set(["creator", "agency", "clipper"]);

/** Everybody, the last one to sign up first. */
export function OwnerPeople({ people, count, locale, t }: { people: OwnerPerson[]; count: number; locale: Locale; t: Translator }) {
  return (
    <Section
      id="people"
      title={t("ws.admin.people.all")}
      meta={people.length < count ? t("ws.admin.people.some", { shown: people.length, count }) : String(count)}
    >
      <FirstLines
        more={(left) => t("ws.admin.more", { count: left })}
        lines={people.map((person) => (
          <PersonLine key={person.id} person={person} locale={locale} t={t} />
        ))}
      />
    </Section>
  );
}

/** Somebody, how far they went, and the letter that goes with it. `at`: they are listed under that place already. */
export function PersonLine({ person, at = false, locale, t }: { person: OwnerPerson; at?: boolean; locale: Locale; t: Translator }) {
  const about = aboutOf(person);
  return (
    <li className="flex items-center gap-4 py-3.5">
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
          <span className="min-w-0 truncate text-[15px] font-medium">{person.email}</span>
          <Standing person={person} t={t} />
        </p>
        <p className="mt-0.5 text-[13px] leading-relaxed text-muted-foreground first-letter:uppercase">
          {inOneLine(lineOf(person, at, locale, t))}
        </p>
      </div>
      <WriteTo email={person.email} letter={about && letterOn(about, t)} t={t} quiet />
    </li>
  );
}

function lineOf(person: OwnerPerson, at: boolean, locale: Locale, t: Translator): Array<string | null> {
  const joined = formatRelative(person.joined_at, locale);
  const here = person.here_at && formatRelative(person.here_at, locale);
  return [
    person.trade && TRADES.has(person.trade) ? t(`ws.trade.${person.trade as "creator" | "agency" | "clipper"}.name`) : null,
    at ? null : t(`ws.admin.people.at.${person.step}`),
    person.plan ? t("ws.admin.people.left", { count: person.clips_left }) : null,
    t("ws.admin.people.joined", { ago: joined }),
    here && here !== joined ? t("ws.admin.people.here", { ago: here }) : null,
  ];
}

function Standing({ person, t }: { person: OwnerPerson; t: Translator }) {
  if (person.paid_status === "past_due") return <Badge tone="bad">{t("ws.admin.people.unpaid")}</Badge>;
  if (person.plan)
    return (
      <Badge tone={person.ending ? "wait" : "ok"}>
        {t("ws.admin.people.plan", { plan: person.plan })}
        {person.ending ? `, ${t("ws.admin.people.ending")}` : null}
      </Badge>
    );
  return person.wants_plan ? <Badge tone="active">{t("ws.admin.people.wants")}</Badge> : null;
}

type About = NonNullable<ReturnType<typeof aboutOf>> | "failed" | "report";

/** A letter already begun: it opens in the mail app, where it is read and changed before it leaves. */
export const letterOn = (about: About, t: Translator, values?: Record<string, string>): Letter => ({
  subject: t(`ws.admin.letters.${about}.subject`),
  body: t(`ws.admin.letters.${about}.body`, values),
});

/** On a phone the sign is enough, unless it is `said`. */
export function WriteTo({
  email,
  letter,
  quiet = false,
  said = false,
  signOnly = false,
  t,
}: {
  email: string;
  letter: Letter | null;
  quiet?: boolean;
  said?: boolean;
  /** Where there is no room for the word, on any screen. */
  signOnly?: boolean;
  t: Translator;
}) {
  return (
    <Button
      asChild
      variant={quiet ? "ghost" : "outline"}
      size={signOnly ? "icon" : "sm"}
      className={said || signOnly ? undefined : "max-md:w-11 max-md:px-0"}
    >
      <a href={mailTo(email, letter)} aria-label={t("ws.admin.todo.writeTo", { email })}>
        <MailIcon aria-hidden="true" />
        {signOnly ? null : <span className={said ? undefined : "max-md:sr-only"}>{t("ws.admin.todo.write")}</span>}
      </a>
    </Button>
  );
}
