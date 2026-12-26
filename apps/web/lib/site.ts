export const SITE = {
  url: process.env.NEXT_PUBLIC_SITE_URL ?? "https://www.clipsfactory.app",
  // The free trial (trial plan + paid download) ships behind this flag so
  // the marketing copy never promises it before the product does it.
  trialEnabled: process.env.NEXT_PUBLIC_TRIAL_ENABLED === "1",
  name: "ClipFactory",
  legalName: "ClipFactory",
  contactEmail: "clipfactoryas@gmail.com",
  founder: "Augustin Demeaux",
} as const;
