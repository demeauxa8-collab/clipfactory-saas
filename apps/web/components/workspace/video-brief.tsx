import { Disclosure } from "@/components/workspace/parts";
import { ReportProblem } from "@/components/workspace/report-problem";
import { Button } from "@/components/workspace/ui/button";
import type { Translator } from "@/lib/i18n/translate";
import { typeset } from "@/lib/typeset";
import type { Rule } from "@/lib/workspace/brief";

/** Rules shown before "see the others". */
const RULES_SHOWN = 6;

/** The brief a video is clipped for, and what was read in it: its owner sees what was missed. */
export function VideoBrief({
  videoId,
  brief,
  rules,
  running,
  clips,
  t,
}: {
  videoId: string;
  brief: string;
  /** Null when nobody read it. */
  rules: Rule[] | null;
  running: boolean;
  /** How many clips there are to check. */
  clips: number;
  t: Translator;
}) {
  const held = rules?.filter(({ kind }) => kind === "length" || kind === "clip") ?? [];
  const theirs = rules?.filter((rule) => !held.includes(rule)) ?? [];
  const state = rules ? (rules.length > 0 ? null : "nothing") : running ? "reading" : clips > 0 ? "unread" : null;
  return (
    <section aria-labelledby="video-brief">
      <h2 id="video-brief" className="text-[17px] leading-tight font-semibold tracking-[-0.01em]">
        {t("ws.brief.title")}
      </h2>
      {state ? (
        <p className="mt-1.5 text-[14px] leading-relaxed text-muted-foreground">{t(`ws.brief.${state}`)}</p>
      ) : null}
      {held.length > 0 ? (
        <>
          <p className="mt-1.5 text-[14px] leading-relaxed text-muted-foreground">{t("ws.brief.rules")}</p>
          <Rules rules={held} t={t} />
        </>
      ) : null}
      {theirs.length > 0 ? (
        <>
          <h3 className="mt-4 text-[14px] leading-5 font-semibold">{t("ws.brief.yours")}</h3>
          <Rules rules={theirs} t={t} />
        </>
      ) : null}
      <div className="mt-3">
        <Disclosure label={t("ws.brief.whole")}>
          <p className="mt-1 text-[14px] leading-relaxed whitespace-pre-line [overflow-wrap:anywhere]">{brief}</p>
        </Disclosure>
      </div>
      {rules ? (
        <ReportProblem ofBrief subject={{ jobId: videoId }}>
          <Button variant="link" className="mt-1 text-[13px] font-normal text-muted-foreground hover:text-foreground">
            {t("ws.report.brief")}
          </Button>
        </ReportProblem>
      ) : null}
    </section>
  );
}

function Rules({ rules, t }: { rules: Rule[]; t: Translator }) {
  // One line hidden behind a press would cost more than it saves.
  const shown = rules.length > RULES_SHOWN + 1 ? RULES_SHOWN : rules.length;
  const list = (part: Rule[]) => (
    <ul className="mt-2 space-y-2">
      {part.map((rule, index) => (
        <li key={index} className="text-[14px] leading-snug [overflow-wrap:anywhere]">
          {typeset(rule.brief)}
        </li>
      ))}
    </ul>
  );
  return (
    <>
      {list(rules.slice(0, shown))}
      {shown < rules.length ? (
        <Disclosure label={t("ws.brief.more", { count: rules.length - shown })}>{list(rules.slice(shown))}</Disclosure>
      ) : null}
    </>
  );
}
