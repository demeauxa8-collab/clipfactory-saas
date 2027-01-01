"use client";

import * as React from "react";
import { CheckIcon } from "lucide-react";
import { WayOut } from "@/components/workspace/problem";
import { Button } from "@/components/workspace/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/workspace/ui/dialog";
import { Textarea } from "@/components/workspace/ui/input";
import { useReport } from "@/components/workspace/use-report";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { SITE } from "@/lib/site";
import { REPORT_MAX, saysSomething, type ReportSubject } from "@/lib/workspace/report";

/** The letters left are worth a line only near the end. */
const COUNT_FROM = 200;

/** Kept until it is sent, whichever button opened the window: closing it is not giving up. */
let draft = "";

/** "This does not work", from wherever it is seen. The button is the child. */
export function ReportProblem({
  subject = {},
  ofBrief = false,
  children,
}: {
  subject?: ReportSubject;
  /** We misread a rule of their campaign: the window asks which one. */
  ofBrief?: boolean;
  children: React.ReactElement;
}) {
  const { t } = useI18n();
  const report = useReport();
  const id = React.useId();
  const field = React.useRef<HTMLTextAreaElement>(null);
  const [message, setMessage] = React.useState("");
  const [status, setStatus] = React.useState<"writing" | "sending" | "sent">("writing");
  const [problem, setProblem] = React.useState<(DescribedError & { ofMessage: boolean }) | null>(null);

  function write(next: string) {
    draft = next;
    setMessage(next);
    setProblem(null);
  }

  async function send(event: React.FormEvent) {
    event.preventDefault();
    if (status === "sending") return;
    if (!saysSomething(message)) {
      setProblem({ message: t("ws.report.empty"), ofMessage: true });
      field.current?.focus();
      return;
    }
    setStatus("sending");
    setProblem(null);
    try {
      await report(message, subject);
      write("");
      setStatus("sent");
    } catch (caught) {
      setProblem({ ...describeApiError(caught, t), ofMessage: false });
      setStatus("writing");
    }
  }

  return (
    <Dialog
      onOpenChange={(open) => {
        if (!open || status === "sending") return;
        setMessage(draft);
        setStatus("writing");
      }}
    >
      <DialogTrigger asChild>{children}</DialogTrigger>
      <DialogContent closeLabel={t("common.close")} className="max-w-[480px]">
        {status === "sent" ? (
          <div role="status">
            <DialogTitle className="flex items-center gap-2">
              <CheckIcon aria-hidden="true" className="size-5 shrink-0 text-ok" />
              {t("ws.report.sentTitle")}
            </DialogTitle>
            <DialogDescription className="mt-2">{t("ws.report.sentBody", { email: SITE.contactEmail })}</DialogDescription>
            <DialogClose asChild>
              <Button autoFocus variant="outline" className="mt-5 max-md:w-full">
                {t("common.close")}
              </Button>
            </DialogClose>
          </div>
        ) : (
          <form onSubmit={send} noValidate>
            <DialogTitle>{t(ofBrief ? "ws.report.brief" : "ws.report.title")}</DialogTitle>
            <div className="mt-4 mb-1.5 flex items-baseline justify-between gap-3">
              <label htmlFor={id} className="text-[14px] font-medium">
                {t(ofBrief ? "ws.report.briefLabel" : "ws.report.label")}
              </label>
              {REPORT_MAX - message.length <= COUNT_FROM ? (
                <span className="text-[13px] text-muted-foreground tabular-nums">
                  {t("ws.report.left", { count: REPORT_MAX - message.length })}
                </span>
              ) : null}
            </div>
            <Textarea
              ref={field}
              id={id}
              value={message}
              onChange={(event) => write(event.target.value)}
              // What was kept goes on where it stopped.
              onFocus={({ currentTarget: { value }, currentTarget }) => currentTarget.setSelectionRange(value.length, value.length)}
              placeholder={t(ofBrief ? "ws.report.briefExample" : "ws.report.example")}
              maxLength={REPORT_MAX}
              readOnly={status === "sending"}
              aria-invalid={problem?.ofMessage || undefined}
              aria-describedby={problem ? `${id}-problem` : undefined}
              className="max-h-[40dvh] min-h-28"
            />
            {problem ? (
              <p id={`${id}-problem`} role="alert" className="mt-2 text-[13px] leading-relaxed text-destructive">
                {problem.message} <WayOut error={problem} />
              </p>
            ) : null}
            <DialogDescription className="mt-2 text-[13px]">{t("ws.report.joined")}</DialogDescription>
            {/* Never `disabled`: the focus would leave the window, and a failed send needs a second press. */}
            <Button type="submit" inactive={status === "sending"} className="mt-5 max-md:w-full">
              {t(status === "sending" ? "ws.report.sending" : "ws.report.send")}
            </Button>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
