import {
  BellIcon,
  CheckIcon,
  CircleAlertIcon,
  CircleIcon,
  ClockIcon,
  LoaderCircleIcon,
  PencilIcon,
  SendIcon,
  type LucideIcon,
} from "lucide-react";
import { Badge } from "@/components/workspace/parts";
import { useI18n } from "@/lib/i18n/client";
import type { Turn } from "@/lib/workspace/prospects";

const LOOKS: Record<Turn, { tone: React.ComponentProps<typeof Badge>["tone"]; icon: LucideIcon }> = {
  send: { tone: "active", icon: SendIcon },
  remind: { tone: "wait", icon: BellIcon },
  ask: { tone: "active", icon: PencilIcon },
  stopped: { tone: "bad", icon: CircleAlertIcon },
  yes: { tone: "ok", icon: CheckIcon },
  making: { tone: "neutral", icon: LoaderCircleIcon },
  waiting: { tone: "neutral", icon: ClockIcon },
  no: { tone: "neutral", icon: CircleIcon },
};

/** Where things stand with somebody, in two words. */
export function TurnBadge({ turn }: { turn: Turn }) {
  const { t } = useI18n();
  const { tone, icon: Icon } = LOOKS[turn];
  return (
    <Badge tone={tone}>
      <Icon aria-hidden="true" className={turn === "making" ? "animate-spin motion-reduce:animate-none" : undefined} />
      {t(`ws.prospects.turns.${turn}`)}
    </Badge>
  );
}
