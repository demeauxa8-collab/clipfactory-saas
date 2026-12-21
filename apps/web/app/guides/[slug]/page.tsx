import { notFound } from "next/navigation";

import { GuidePage, guideMetadata, guideSlugs } from "@/components/site/seo-pages";

export const dynamicParams = false;

export function generateStaticParams() {
  return guideSlugs().map((slug) => ({ slug }));
}

export async function generateMetadata({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  return guideMetadata(slug);
}

export default async function Page({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  if (!guideSlugs().includes(slug)) notFound();
  return <GuidePage slug={slug} />;
}
