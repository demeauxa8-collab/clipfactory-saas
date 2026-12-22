"use client";

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { ClientReview } from "@/components/agency/client-review";

/** `?panne=1`: the first answer does not go through. `?expire=1`: the link is dead. `?apercu=1`: the agency looks. */
export function ReviewLab({ token }: { token: string }) {
  const params = useSearchParams();
  const failures = React.useRef(params.get("panne") ? 1 : 0);
  return (
    <ClientReview
      campaignId={params.get("expire") ? "" : token}
      trial={params.get("apercu") === "1"}
      send={async () => {
        if (failures.current > 0) {
          failures.current -= 1;
          return false;
        }
        return true;
      }}
    />
  );
}
