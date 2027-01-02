import { notFound } from "next/navigation";
import { ProspectRecord } from "@/components/workspace/prospects/prospect-record";
import { getI18n } from "@/lib/i18n/server";
import { requireAccount } from "@/lib/workspace/account";
import { usualMinutes } from "@/lib/workspace/pace";
import { clipOf, getProspect, getSender, listByTurn, today } from "@/lib/workspace/prospect-queries";
import { calledOf, turnOf, YOURS } from "@/lib/workspace/prospects";

type Props = { params: Promise<{ id: string }> };

export async function generateMetadata({ params }: Props) {
  const { id } = await params;
  const [{ t }, detail] = await Promise.all([getI18n(), getProspect(id).catch(() => null)]);
  return { title: detail ? calledOf(detail.prospect) : t("ws.prospects.title") };
}

/** Somebody to win: their clip, the message for them, and what came of it. */
export default async function ProspectPage({ params }: Props) {
  const { id } = await params;
  const account = await requireAccount();
  if (!account.prospects) notFound();
  const [detail, sender, groups, minutes] = await Promise.all([
    getProspect(id),
    getSender(),
    listByTurn(),
    usualMinutes(),
  ]);
  if (!detail) notFound();

  const { prospect, letters, video, clips } = detail;
  const order = groups.flatMap(({ people }) => people);
  const index = order.findIndex((one) => one.id === id);
  const href = (one: { id: string } | undefined) => (one ? `/app/prospects/${one.id}` : null);
  const waiting = groups.flatMap(({ turn, people }) => (YOURS.has(turn) ? people : [])).find((one) => one.id !== id);
  return (
    <ProspectRecord
      key={id}
      detail={detail}
      turn={turnOf({ prospect, letters, clip: clipOf(video && { ...video, clips }) }, today())}
      sender={sender}
      nav={{
        previous: href(order[index - 1]),
        next: href(order[index + 1]),
        position: index + 1,
        total: order.length,
        waiting: waiting ? { href: href(waiting)!, who: calledOf(waiting) } : null,
      }}
      minutes={minutes}
      admission={account.admission}
      locked={account.downloadsLocked}
      plan={account.starter}
    />
  );
}
