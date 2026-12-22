import type { Viewport } from "next";
import { LabFrame } from "../../agency/_lab/frame";
import { ReviewLab } from "../../agency/_lab/review";

export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover" };

export default async function Page({ params }: { params: Promise<{ token: string }> }) {
  return (
    <LabFrame>
      <ReviewLab token={(await params).token} />
    </LabFrame>
  );
}
