import type { Metadata, Viewport } from "next";
import { AgencyShell } from "@/components/agency/shell";
import { LabFrame } from "./_lab/frame";
import { LabThemeMenu } from "./_lab/theme";

export const metadata: Metadata = { title: "Agency lab", robots: { index: false, follow: false } };
export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover" };

export default function AgencyLabLayout({ children }: { children: React.ReactNode }) {
  return (
    <LabFrame>
      <AgencyShell themeMenu={<LabThemeMenu />}>{children}</AgencyShell>
    </LabFrame>
  );
}
