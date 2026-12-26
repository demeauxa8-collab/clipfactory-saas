import { openPlans } from "@/content/plans";

/** The plans on sale, as the pricing page shows them: a plan that is not open is not an offer. */
export const planOffers = (plans = openPlans()) =>
  plans.map(({ name, price }) => ({
    "@type": "Offer",
    name,
    price: price.toString(),
    priceCurrency: "EUR",
    availability: "https://schema.org/InStock",
    priceSpecification: {
      "@type": "UnitPriceSpecification",
      price: price.toString(),
      priceCurrency: "EUR",
      billingDuration: "P1M",
      unitCode: "MON",
    },
  }));
