"use client";

import * as React from "react";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { Problem } from "@/components/workspace/problem";
import { ActButton } from "@/components/workspace/prospects/act-button";
import type { ActOnProspect } from "@/components/workspace/prospects/use-prospect";
import { Button } from "@/components/workspace/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/workspace/ui/dialog";
import { useI18n } from "@/lib/i18n/client";

/** Somebody who asked to be left alone leaves with their messages. It cannot be undone: it is asked. */
export function ForgetProspect({ who, act }: { who: string; act: ActOnProspect }) {
  const { t } = useI18n();
  const router = useRouter();
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button variant="link" className="text-[13px] font-normal text-muted-foreground hover:text-foreground">
          {t("ws.prospects.forget.open")}
        </Button>
      </DialogTrigger>
      <DialogContent closeLabel={t("common.close")}>
        <DialogTitle>{t("ws.prospects.forget.title", { who })}</DialogTitle>
        <DialogDescription className="mt-2">{t("ws.prospects.forget.body")}</DialogDescription>
        {act.error ? <Problem error={act.error} className="mt-3" /> : null}
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <DialogClose asChild>
            <Button variant="outline">{t("ws.edit.cancel")}</Button>
          </DialogClose>
          <ActButton
            act={act}
            name="forget"
            className="bg-destructive text-background hover:bg-destructive/90"
            onClick={async () => {
              if (await act.run("forget", act.forget)) router.push("/app/prospects" as Route);
            }}
          >
            {t("ws.prospects.forget.confirm")}
          </ActButton>
        </div>
      </DialogContent>
    </Dialog>
  );
}
