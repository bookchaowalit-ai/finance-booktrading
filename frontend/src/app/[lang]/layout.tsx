/**
 * Locale Layout - Dynamic [lang] route
 */
import { notFound } from 'next/navigation';
import { fontClassName, inter, preloadFonts } from '@/lib/fonts';
import '../globals.css';

const supportedLocales = ['en', 'th'];

export function generateStaticParams() {
  return supportedLocales.map((locale) => ({ lang: locale }));
}

export const metadata = {
  title: 'TradeBot Pro',
  description: 'TradeBot Pro: rule-based, paper-first crypto trading bots',
  metadataBase: new URL('https://booktrading.bookchaowalit.com'),
  openGraph: {
    type: 'website',
    siteName: 'TradeBot Pro',
    title: 'TradeBot Pro — rule-based, paper-first crypto trading bots',
    description: 'TradeBot Pro has rule-based trading bots that run on paper first, with kill switches before any real execution.',
  },
};

interface LocaleLayoutProps {
  children: React.ReactNode;
  params: Promise<{ lang: string }>;
}

export default async function LocaleLayout({
  children,
  params,
}: LocaleLayoutProps) {
  preloadFonts(inter);
  const { lang } = await params;

  if (!supportedLocales.includes(lang)) {
    notFound();
  }

  return (
    <html lang={lang} className={fontClassName}>
      <head />
      <body>
        <a className="skip-link" href="#main-content">
          {lang === 'th' ? 'ข้ามไปเนื้อหาหลัก' : 'Skip to main content'}
        </a>
        {children}
      </body>
    </html>
  );
}
