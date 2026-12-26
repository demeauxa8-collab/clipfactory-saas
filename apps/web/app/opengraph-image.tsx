import { ImageResponse } from "next/og";

import { euros } from "@/content/fill";
import { PLANS } from "@/content/plans";
import { SITE } from "@/lib/site";

export const runtime = "edge";
export const alt = `${SITE.name} : un lien, le montage d’un pro.`;
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

// Every element that holds more than one child sets `display: flex`: the
// image renderer rejects anything else and the share image came out empty.
export default function OgImage() {
  const host = new URL(SITE.url).host.replace(/^www\./, "");
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          background: "#08090a",
          color: "#f6f6f8",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "76px 80px",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 18 }}>
          <div style={{ display: "flex", alignItems: "flex-end", gap: 6, height: 40 }}>
            <div style={{ width: 9, height: 40, borderRadius: 3, background: "#f6f6f8" }} />
            <div style={{ width: 9, height: 26, borderRadius: 3, background: "#0071e3" }} />
            <div style={{ width: 9, height: 33, borderRadius: 3, background: "#f6f6f8" }} />
          </div>
          <div style={{ display: "flex", fontSize: 34, fontWeight: 600, letterSpacing: -1 }}>{SITE.name}</div>
        </div>

        <div style={{ display: "flex", flexDirection: "column" }}>
          <div style={{ display: "flex", fontSize: 26, color: "#9b9ba1", letterSpacing: 1, textTransform: "uppercase" }}>
            Monteur IA pour vidéos longues
          </div>
          <div style={{ display: "flex", marginTop: 22, fontSize: 104, fontWeight: 600, letterSpacing: -5, lineHeight: 1 }}>
            Un lien.
          </div>
          <div style={{ display: "flex", fontSize: 104, fontWeight: 600, letterSpacing: -5, lineHeight: 1.06 }}>
            Le montage d’un pro.
          </div>
        </div>

        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 24, color: "#9b9ba1" }}>
          <div style={{ display: "flex" }}>{PLANS.starter.clips} clips par mois, {euros(PLANS.starter.price, "fr")}</div>
          <div style={{ display: "flex", color: "#f6f6f8" }}>{host}</div>
        </div>
      </div>
    ),
    { ...size },
  );
}
