import type { Metadata } from "next";

import {
  LandingPage,
  landingMetadata,
} from "@/components/marketing/landing-page";

export const metadata: Metadata = landingMetadata("en");

export default function EnglishHomePage() {
  return <LandingPage locale="en" />;
}
