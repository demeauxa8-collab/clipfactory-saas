"use client";

import { Bubble, Notification, OnTheirVideo, TheirPhone, type Said } from "@/components/workspace/prospects/their-phone";
import { ClipThumb } from "@/components/workspace/thumb";
import { useI18n } from "@/lib/i18n/client";
import { noticeOf } from "@/lib/workspace/prospects";

/** Two people who do not exist, and what the two links became for them. */
const WHO = "Nolwa";
const FROM = "Sohan";
const LIVE = "/media/app/sample-live.webp";

/** The whole of it, said to be an example before it is read. */
export function SamplePhone() {
  const { locale, t } = useI18n();
  const first = t("ws.prospects.first.sample.first");
  const thread: Said[] = [
    { key: "first", side: "us", text: first },
    { key: "yes", side: "them", text: t("ws.prospects.first.sample.yes") },
    {
      key: "clip",
      side: "us",
      text: t("ws.prospects.first.sample.clip"),
      film: { still: `/media/app/sample-clip-${locale}.webp`, seconds: 17 },
    },
  ];
  return (
    <figure>
      <figcaption className="mb-4">
        <span className="block text-[15px] font-semibold">{t("ws.prospects.first.sample.title")}</span>
        <span className="mt-0.5 block text-[13px] leading-relaxed text-muted-foreground">
          {t("ws.prospects.first.sample.caption")}
        </span>
      </figcaption>
      <TheirPhone
        who={WHO}
        from={FROM}
        network="tiktok"
        still={LIVE}
        choices={[{ text: first, subject: "" }]}
        thread={thread}
        folded={false}
      />
    </figure>
  );
}

/** A piece of the same example, under the step that makes it: where there is no room for the phone. */
export function SamplePiece({ of }: { of: "clip" | "letter" | "send" }) {
  const { locale, t } = useI18n();
  if (of === "clip")
    return <ClipThumb url={`/media/app/sample-clip-${locale}.webp`} className="w-20 rounded-(--radius-clip)" />;
  if (of === "letter")
    return (
      <OnTheirVideo still={LIVE} className="max-w-[420px] rounded-lg p-3">
        <Notification from={FROM} network="tiktok">
          {noticeOf(t("ws.prospects.first.sample.first"))}
        </Notification>
      </OnTheirVideo>
    );
  return <Bubble said={{ key: "yes", side: "them", text: t("ws.prospects.first.sample.yes") }} who={WHO} />;
}
