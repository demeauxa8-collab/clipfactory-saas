import type { Metadata } from "next";

import {
  LandingPage,
  landingMetadata,
} from "@/components/marketing/landing-page";

export const metadata: Metadata = landingMetadata("fr");

export default function HomePage() {
  return <LandingPage locale="fr" />;
}
