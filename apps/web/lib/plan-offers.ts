import { LIVE } from "@/content/launch";
import { openPlans } from "@/content/plans";

/**
 * The plans, as the pricing page shows them: a plan that is not open is not an offer, and
 * none is said to be in stock before it can be paid for.
 */
export const planOffers = (plans = openPlans(), payments: boolean = LIVE.payments) =>
  plans.map(({ name, price }) => ({
    "@type": "Offer",
    name,
    price: price.toString(),
    priceCurrency: "EUR",
    ...(payments ? { availability: "https://schema.org/InStock" } : {}),
    priceSpecification: {
      "@type": "UnitPriceSpecification",
      price: price.toString(),
      priceCurrency: "EUR",
      billingDuration: "P1M",
      unitCode: "MON",
    },
  }));
