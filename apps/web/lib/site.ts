export const SITE = {
  url: process.env.NEXT_PUBLIC_SITE_URL ?? "https://www.clipsfactory.app",
  // The free trial (trial plan + paid download) ships behind this flag so
  // the marketing copy never promises it before the product does it.
  trialEnabled: process.env.NEXT_PUBLIC_TRIAL_ENABLED === "1",
  // Turned on once a real payment has gone through, from the button to the clips.
  paymentsOpen: process.env.NEXT_PUBLIC_PAYMENTS_OPEN === "1",
  name: "ClipFactory",
  legalName: "ClipFactory",
  contactEmail: "clipfactoryas@gmail.com",
  founder: "Augustin Demeaux",
} as const;
