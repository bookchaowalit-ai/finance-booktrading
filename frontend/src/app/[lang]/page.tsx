import LandingPageClient from './LandingPageClient';

interface PageProps {
  params: Promise<{ lang: string }>;
}

export default async function LandingPage({ params }: PageProps) {
  const { lang } = await params;
  // The public site has no backend (docs/diagrams/README.md, finding 1). Docker
  // deployments set BACKEND_URL, the same variable next.config.js proxies to.
  const hosted = Boolean(process.env.BACKEND_URL || process.env.NEXT_PUBLIC_API_URL);
  return <LandingPageClient lang={lang} hosted={hosted} />;
}
