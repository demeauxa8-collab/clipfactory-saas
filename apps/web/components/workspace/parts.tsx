import Link from "next/link";
import type { Route } from "next";
import type { ReactNode } from "react";
import {
  AlertTriangleIcon,
  ChevronRightIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  CircleIcon,
  ClockIcon,
  LoaderCircleIcon,
  type LucideIcon,
} from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import type { Translator } from "@/lib/i18n/translate";
import { readableJobStatus, RUNNING_STATUSES } from "@/lib/job-status";
import { cn } from "@/lib/utils";

export function PageTitle({
  media,
  title,
  meta,
  status,
  actions,
}: {
  /** What the thing looks like, before its name. */
  media?: ReactNode;
  title: ReactNode;
  meta?: ReactNode;
  status?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-start gap-4">
      {media}
      <div className={cn("min-w-0 flex-1", media ? "basis-64" : "max-md:basis-full")}>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="min-w-0 text-[24px] leading-tight font-semibold tracking-[-0.02em] [overflow-wrap:anywhere]">
            {title}
          </h1>
          {status}
        </div>
        {meta ? <p className="mt-1 text-[14px] leading-relaxed text-muted-foreground">{meta}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2 max-md:w-full">{actions}</div> : null}
    </div>
  );
}

export function Section({
  id,
  title,
  meta,
  action,
  children,
}: {
  id: string;
  title: string;
  meta?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="mt-10 scroll-mt-16">
      <div className="mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 id={id} className="text-[17px] font-semibold tracking-[-0.01em]">
          {title}
        </h2>
        {meta ? <p className="text-[13px] text-muted-foreground">{meta}</p> : null}
        {action ? <div className="ml-auto">{action}</div> : null}
      </div>
      {children}
    </section>
  );
}

const TONES = {
  neutral: "bg-muted text-muted-foreground",
  active: "bg-primary-soft text-primary",
  ok: "bg-ok-soft text-ok",
  wait: "bg-wait-soft text-wait",
  bad: "bg-destructive-soft text-destructive",
} as const;

export function Badge({ tone = "neutral", children }: { tone?: keyof typeof TONES; children: ReactNode }) {
  return (
    <span
      className={cn(
        "inline-flex h-6 items-center gap-1.5 rounded-full px-2.5 text-[12px] font-medium whitespace-nowrap [&_svg]:size-3.5 [&_svg]:shrink-0",
        TONES[tone],
      )}
    >
      {children}
    </span>
  );
}

export function VideoStatus({ status, t, waiting = false }: { status: string; t: Translator; waiting?: boolean }) {
  if (status === "completed")
    return (
      <Badge tone="ok">
        <CircleCheckIcon aria-hidden="true" />
        {readableJobStatus(status, t)}
      </Badge>
    );
  if (status === "failed")
    return (
      <Badge tone="bad">
        <CircleAlertIcon aria-hidden="true" />
        {readableJobStatus(status, t)}
      </Badge>
    );
  if (status === "queued")
    return (
      <Badge>
        <ClockIcon aria-hidden="true" />
        {waiting ? t("jobStatus.waiting") : readableJobStatus(status, t)}
      </Badge>
    );
  if (RUNNING_STATUSES.has(status))
    return (
      <Badge tone="active">
        <LoaderCircleIcon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
        {readableJobStatus(status, t)}
      </Badge>
    );
  return (
    <Badge>
      <CircleIcon aria-hidden="true" />
      {readableJobStatus(status, t)}
    </Badge>
  );
}

const NOTICES = {
  wait: { icon: AlertTriangleIcon, box: "border-wait/25 bg-wait-soft", ink: "text-wait" },
  bad: { icon: AlertTriangleIcon, box: "border-destructive/25 bg-destructive-soft", ink: "text-destructive" },
  ok: { icon: CircleCheckIcon, box: "border-ok/25 bg-ok-soft", ink: "text-ok" },
  still: { icon: CircleIcon, box: "border-border bg-surface", ink: "text-muted-foreground" },
  busy: {
    icon: LoaderCircleIcon,
    box: "border-border bg-surface",
    ink: "animate-spin text-primary motion-reduce:animate-none",
  },
} as const;

/** Something needs the reader: what happened, then what to do about it. */
export function Notice({
  title,
  children,
  action,
  tone = "wait",
  icon,
  role,
}: {
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  tone?: keyof typeof NOTICES;
  /** When the sign of the tone says more than what happened: a reminder is not a warning. */
  icon?: LucideIcon;
  role?: "alert" | "status";
}) {
  const { icon: usual, box, ink } = NOTICES[tone];
  const Icon = icon ?? usual;
  return (
    <div
      role={role}
      className={cn("flex flex-wrap items-start gap-x-4 gap-y-3 rounded-lg border p-4 text-[14px]", box)}
    >
      <Icon aria-hidden="true" className={cn("mt-0.5 size-4 shrink-0", ink)} />
      <div className="min-w-0 flex-1 basis-60">
        <p className="font-semibold">{title}</p>
        {children ? <div className="mt-0.5 max-w-[68ch] leading-relaxed">{children}</div> : null}
      </div>
      {action ? <div className="flex flex-wrap items-center gap-2 max-md:pl-8">{action}</div> : null}
    </div>
  );
}

/** What can wait: one press away, in place. */
export function Disclosure({
  label,
  onOpen,
  children,
}: {
  label: ReactNode;
  onOpen?: () => void;
  children: ReactNode;
}) {
  return (
    <details className="group" onToggle={onOpen && ((event) => event.currentTarget.open && onOpen())}>
      <summary className="flex w-fit cursor-pointer list-none items-center gap-1 rounded-sm py-1 text-[13px] text-muted-foreground outline-none select-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring max-md:py-3 [&::-webkit-details-marker]:hidden">
        <ChevronRightIcon
          aria-hidden="true"
          className="size-3.5 transition-transform duration-150 ease-out group-open:rotate-90 motion-reduce:transition-none"
        />
        {label}
      </summary>
      {children}
    </details>
  );
}

export function EmptyBox({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-input bg-surface px-6 py-8 text-center">
      <p className="text-[15px] font-semibold">{title}</p>
      {children ? (
        <p className="mx-auto mt-1 max-w-[56ch] text-[14px] leading-relaxed text-muted-foreground">{children}</p>
      ) : null}
      {action ? <div className="mt-4 flex justify-center">{action}</div> : null}
    </div>
  );
}

export function ButtonLink({
  href,
  ...props
}: { href: string } & Omit<React.ComponentProps<typeof Button>, "asChild">) {
  const { children, ...rest } = props;
  return (
    <Button asChild {...rest}>
      <Link href={href as Route}>{children}</Link>
    </Button>
  );
}
