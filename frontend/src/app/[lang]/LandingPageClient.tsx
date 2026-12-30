'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import {
  TrendingUp,
  Bot,
  BarChart3,
  Shield,
  Zap,
  Globe,
  ChevronRight,
  Info,
  Github,
  Menu,
  X,
} from 'lucide-react';
import LoginModal from '@/components/LoginModal';
import { fetchLiveStats, type LiveStats } from '@/services/liveStats';
import BackendOfflineBanner from '@/components/BackendOfflineBanner';
import LanguageSelector from '@/components/LanguageSelector';

const REPO_URL = 'https://github.com/bookchaowalit-ai/finance-booktrading';

// ─── Translations ─────────────────────────────────────────────────────────────
export const t = (lang: string, key: string): string => {
  const translations: Record<string, Record<string, string>> = {
    en: {
      nav_features: 'Features',
      nav_contact: 'Contact',
      nav_login: 'Login',
      nav_dashboard: 'Go to Dashboard',
      hero_badge: 'Automated Trading System',
      hero_title: 'Trade Smarter,',
      hero_title2: 'Not Harder',
      hero_desc:
        'TradeBot Pro runs rule-based grid, DCA and trend bots on technical indicators (moving averages, RSI, ADX). It starts in observe-only paper mode, and a kill switch halts trading when risk limits are hit.',
      hero_cta: 'Get Started Free',
      hero_cta2: 'View Dashboard',
      show_title: 'This site only introduces the project',
      show_body: 'The trading system does not run here, so there is no sign-up, login or live data. The code is public and you can run it on your own machine.',
      show_cta: 'See what it does',
      show_code: 'View the code on GitHub',
      features_title: 'Why TradeBot Pro?',
      features_subtitle: 'What the system does, and where it stops',
      feat1_title: 'Rule-based Strategies',
      feat1_desc: 'Grid trading, DCA and trend-following bots with clear entry and exit rules you can backtest and paper-trade first.',
      feat2_title: 'Real-time Analytics',
      feat2_desc: 'Charts, technical indicators and the portfolio on one dashboard.',
      feat3_title: 'Encrypted Exchange Keys',
      feat3_desc: 'Exchange API secrets are encrypted before they are saved on the server you run.',
      feat4_title: 'Connected to Binance',
      feat4_desc: 'Reads prices and sends orders through the Binance API. Real orders stay off until you turn them on.',
      feat5_title: 'Thai and English',
      feat5_desc: 'The interface is available in both languages.',
      feat6_title: 'Risk Management',
      feat6_desc: 'Stop-loss, take-profit and position sizing, plus a kill switch. They limit losses; they cannot prevent them.',
      contact_title: 'Get in Touch',
      contact_subtitle: 'Questions about this project go to its developer.',
      contact_cta: 'Contact the developer',
      footer_desc: 'Rule-based, paper-first trading bots for cryptocurrency markets.',
      footer_product: 'Product',
      footer_rights: '© 2026 TradeBot Pro. All rights reserved.',
    },
    th: {
      nav_features: 'ฟีเจอร์',
      nav_contact: 'ติดต่อ',
      nav_login: 'เข้าสู่ระบบ',
      nav_dashboard: 'ไปยังแดชบอร์ด',
      hero_badge: 'ระบบเทรดอัตโนมัติ',
      hero_title: 'เทรดอย่างชาญฉลาด',
      hero_title2: 'ไม่ใช่แค่พยายาม',
      hero_desc:
        'TradeBot Pro รันบอท Grid, DCA และตามเทรนด์แบบตามกฎ โดยใช้ indicator ทางเทคนิค (เส้นค่าเฉลี่ย, RSI, ADX) เริ่มจากโหมดเทรดกระดาษแบบดูอย่างเดียว และมี kill switch หยุดการเทรดเมื่อถึงขีดจำกัดความเสี่ยง',
      hero_cta: 'เริ่มต้นฟรี',
      hero_cta2: 'ดูแดชบอร์ด',
      show_title: 'เว็บนี้เป็นหน้าแนะนำโปรเจกต์',
      show_body: 'ระบบเทรดไม่ได้รันอยู่บนเว็บนี้ จึงยังไม่มีการสมัคร เข้าสู่ระบบ หรือข้อมูลสด โค้ดเปิดสาธารณะ นำไปรันบนเครื่องของคุณเองได้',
      show_cta: 'ดูว่าทำอะไรได้',
      show_code: 'ดูโค้ดบน GitHub',
      features_title: 'ทำไมต้อง TradeBot Pro?',
      features_subtitle: 'ระบบทำอะไรได้ และหยุดเมื่อไร',
      feat1_title: 'กลยุทธ์แบบตามกฎ',
      feat1_desc: 'บอท Grid Trading, DCA และตามเทรนด์ ที่มีกฎเข้าและออกชัดเจน ทดสอบย้อนหลังและเทรดกระดาษได้ก่อน',
      feat2_title: 'วิเคราะห์ข้อมูลเรียลไทม์',
      feat2_desc: 'ดูกราฟ อินดิเคเตอร์ และพอร์ตในแดชบอร์ดเดียว',
      feat3_title: 'เข้ารหัสคีย์ของกระดานเทรด',
      feat3_desc: 'API Secret ถูกเข้ารหัสก่อนบันทึกลงเซิร์ฟเวอร์ที่คุณรันเอง',
      feat4_title: 'เชื่อมต่อกับ Binance',
      feat4_desc: 'อ่านราคาและส่งออร์เดอร์ผ่าน API ของ Binance โดยปิดออร์เดอร์จริงไว้จนกว่าคุณจะเปิดเอง',
      feat5_title: 'ใช้ได้ทั้งไทยและอังกฤษ',
      feat5_desc: 'สลับภาษาหน้าจอได้ทั้งสองภาษา',
      feat6_title: 'จัดการความเสี่ยง',
      feat6_desc: 'มี Stop-loss, Take-profit, การกำหนดขนาด Position และ kill switch ช่วยจำกัดการขาดทุน แต่กันการขาดทุนไม่ได้',
      contact_title: 'ติดต่อเรา',
      contact_subtitle: 'มีคำถามเกี่ยวกับโปรเจกต์นี้ ส่งถึงผู้พัฒนาได้โดยตรง',
      contact_cta: 'ติดต่อผู้พัฒนา',
      footer_desc: 'บอทเทรดแบบตามกฎ เริ่มจากเทรดกระดาษ สำหรับตลาด Cryptocurrency',
      footer_product: 'ผลิตภัณฑ์',
      footer_rights: '© 2026 TradeBot Pro. สงวนลิขสิทธิ์ทั้งหมด',
    },
  };
  return translations[lang]?.[key] ?? translations['en']?.[key] ?? key;
};

// ─── Component ─────────────────────────────────────────────────────────────────
/**
 * hosted: a backend is configured for this deployment (see page.tsx). Without
 * one the page is a project showcase: no login, no live figures, no requests
 * to an API that does not exist.
 */
export default function LandingPageClient({ lang, hosted }: { lang: string; hosted: boolean }) {
  const [loginOpen, setLoginOpen] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [isLoggedIn, setIsLoggedIn] = useState(false);
  const [liveStats, setLiveStats] = useState<LiveStats | null>(null);
  // Until the first fetch settles, the stats are loading, not unavailable.
  const [statsLoaded, setStatsLoaded] = useState(false);

  useEffect(() => {
    if (typeof window !== 'undefined') {
      const token = localStorage.getItem('auth_token');
      setIsLoggedIn(!!token);
    }
  }, []);

  // Fetch live bot stats for portfolio proof
  useEffect(() => {
    if (!hosted) return;
    let cancelled = false;
    const load = () =>
      fetchLiveStats()
        .then((stats) => {
          if (!cancelled) setLiveStats(stats);
        })
        .catch(() => {
          if (!cancelled) setLiveStats(null);
        })
        .finally(() => {
          if (!cancelled) setStatsLoaded(true);
        });
    load();
    const interval = setInterval(load, 60000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [hosted]);

  const navLinks = [
    { label: t(lang, 'nav_features'), href: '#features' },
    { label: t(lang, 'nav_contact'), href: '#contact' },
  ];

  const features = [
    { icon: <Bot className="w-7 h-7" />, title: t(lang, 'feat1_title'), desc: t(lang, 'feat1_desc') },
    { icon: <BarChart3 className="w-7 h-7" />, title: t(lang, 'feat2_title'), desc: t(lang, 'feat2_desc') },
    { icon: <Shield className="w-7 h-7" />, title: t(lang, 'feat3_title'), desc: t(lang, 'feat3_desc') },
    { icon: <Zap className="w-7 h-7" />, title: t(lang, 'feat4_title'), desc: t(lang, 'feat4_desc') },
    { icon: <Globe className="w-7 h-7" />, title: t(lang, 'feat5_title'), desc: t(lang, 'feat5_desc') },
    { icon: <TrendingUp className="w-7 h-7" />, title: t(lang, 'feat6_title'), desc: t(lang, 'feat6_desc') },
  ];

  return (
    <div className="min-h-screen bg-slate-950 text-white">
      {/* ── Navbar ─────────────────────────────────────────────────────────── */}
      <header className="fixed top-0 left-0 right-0 z-50 bg-slate-950/80 backdrop-blur-md border-b border-slate-800">
        <div className="max-w-7xl mx-auto px-6 h-16 flex items-center justify-between">
          {/* Logo */}
          <div className="flex items-center gap-2">
            <TrendingUp className="w-7 h-7 text-purple-500" />
            <span className="text-xl font-bold">TradeBot Pro</span>
          </div>

          {/* Desktop nav */}
          <nav className="hidden md:flex items-center gap-8">
            {navLinks.map((link) => (
              <a
                key={link.href}
                href={link.href}
                className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center text-gray-400 hover:text-white text-sm transition"
              >
                {link.label}
              </a>
            ))}
          </nav>

          {/* Right side */}
          <div className="hidden md:flex items-center gap-4">
            <LanguageSelector />
            {!hosted ? null : isLoggedIn ? (
              <Link
                href={`/${lang}/dashboard`}
                className="bg-purple-600 hover:bg-purple-700 text-white text-sm px-4 py-2 rounded-lg transition"
              >
                {t(lang, 'nav_dashboard')}
              </Link>
            ) : (
              <button
                onClick={() => setLoginOpen(true)}
                className="bg-purple-600 hover:bg-purple-700 text-white text-sm px-4 py-2 rounded-lg transition"
              >
                {t(lang, 'nav_login')}
              </button>
            )}
          </div>

          {/* Mobile menu button */}
          <button
            className="md:hidden -mr-2.5 inline-flex h-11 w-11 items-center justify-center text-gray-400 hover:text-white"
            aria-label={lang === 'th' ? 'เปิดเมนู' : 'Open menu'}
            aria-expanded={mobileMenuOpen}
            onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
          >
            {mobileMenuOpen ? <X className="w-6 h-6" /> : <Menu className="w-6 h-6" />}
          </button>
        </div>

        {/* Mobile menu */}
        {mobileMenuOpen && (
          <div className="md:hidden bg-slate-900 border-t border-slate-800 px-6 py-4 space-y-3">
            {navLinks.map((link) => (
              <a
                key={link.href}
                href={link.href}
                onClick={() => setMobileMenuOpen(false)}
                className="flex min-h-[44px] items-center text-gray-300 hover:text-white transition"
              >
                {link.label}
              </a>
            ))}
            <div className="pt-2 flex flex-col gap-3">
              <LanguageSelector />
              {!hosted ? null : isLoggedIn ? (
                <Link
                  href={`/${lang}/dashboard`}
                  className="bg-purple-600 text-white text-sm px-4 py-3 rounded-lg text-center"
                >
                  {t(lang, 'nav_dashboard')}
                </Link>
              ) : (
                <button
                  onClick={() => { setLoginOpen(true); setMobileMenuOpen(false); }}
                  className="bg-purple-600 text-white text-sm px-4 py-3 rounded-lg"
                >
                  {t(lang, 'nav_login')}
                </button>
              )}
            </div>
          </div>
        )}
      </header>

      <main id="main-content" tabIndex={-1} className="outline-none">
      {/* ── Hero ───────────────────────────────────────────────────────────── */}
      <section className="relative pt-24 pb-16 md:pt-32 md:pb-24 px-6 overflow-hidden">
        {/* Glow */}
        <div className="absolute top-0 left-1/2 -translate-x-1/2 w-[800px] h-[400px] bg-purple-600/20 rounded-full blur-3xl pointer-events-none" />

        <div className="max-w-4xl mx-auto text-center relative">
          {hosted ? (
            <BackendOfflineBanner lang={lang} className="mb-8" />
          ) : (
            <div className="mb-8 flex items-start gap-3 rounded-lg border border-slate-600 bg-slate-900 p-4 text-left">
              <Info aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-purple-400" />
              <div className="leading-relaxed">
                <p className="font-semibold">{t(lang, 'show_title')}</p>
                <p className="text-sm text-gray-300">{t(lang, 'show_body')}</p>
              </div>
            </div>
          )}
          <span className="inline-block bg-purple-600/20 text-purple-400 text-sm font-medium px-4 py-1.5 rounded-full border border-purple-500/30 mb-6">
            {t(lang, 'hero_badge')}
          </span>
          <h1 className="text-5xl md:text-7xl font-extrabold leading-snug mb-4">
            {t(lang, 'hero_title')}
            <span className="block text-transparent bg-clip-text bg-gradient-to-r from-purple-400 to-pink-400">
              {t(lang, 'hero_title2')}
            </span>
          </h1>
          <p className="text-gray-400 text-lg md:text-xl max-w-2xl mx-auto mt-6 mb-10 leading-relaxed">
            {t(lang, 'hero_desc')}
          </p>
          <div className="flex flex-col sm:flex-row gap-4 justify-center">
            {hosted ? (
              <>
                <button
                  onClick={() => setLoginOpen(true)}
                  className="bg-purple-600 hover:bg-purple-700 text-white px-8 py-4 rounded-xl font-semibold text-lg transition flex items-center justify-center gap-2"
                >
                  {t(lang, 'hero_cta')}
                  <ChevronRight className="w-5 h-5" />
                </button>
                <Link
                  href={`/${lang}/dashboard`}
                  className="bg-slate-800 hover:bg-slate-700 text-white px-8 py-4 rounded-xl font-semibold text-lg transition text-center"
                >
                  {t(lang, 'hero_cta2')}
                </Link>
              </>
            ) : (
              <>
                <a href="#features" className="bg-purple-600 hover:bg-purple-700 text-white px-8 py-4 rounded-xl font-semibold text-lg transition flex items-center justify-center gap-2">
                  {t(lang, 'show_cta')}
                  <ChevronRight aria-hidden="true" className="w-5 h-5" />
                </a>
                <a href={REPO_URL} className="bg-slate-800 hover:bg-slate-700 text-white px-8 py-4 rounded-xl font-semibold text-lg transition flex items-center justify-center gap-2">
                  <Github aria-hidden="true" className="w-5 h-5" />
                  {t(lang, 'show_code')}
                </a>
              </>
            )}
          </div>

        </div>
      </section>

      {/* ── Live Performance (Portfolio Proof) ────────────────────────────── */}
      {hosted && (
      <section className="py-16 px-6 bg-slate-900/30 border-y border-slate-800">
        <div className="max-w-7xl mx-auto">
          <div className="text-center mb-10">
            {/* "Live" only once a source has actually answered; otherwise say the data is unavailable. */}
            {liveStats ? (
              <div className="inline-flex items-center gap-2 bg-green-600/10 text-green-400 text-sm font-medium px-4 py-1.5 rounded-full border border-green-500/30 mb-4">
                <span className="w-2 h-2 bg-green-500 rounded-full animate-pulse" />
                {lang === 'th' ? 'ได้รับข้อมูลสดแล้ว' : 'Live data received'}
              </div>
            ) : (
              <div className="inline-flex items-center gap-2 bg-slate-700/40 text-gray-300 text-sm font-medium px-4 py-1.5 rounded-full border border-slate-600 mb-4">
                <span className="w-2 h-2 bg-gray-400 rounded-full" />
                {!statsLoaded
                  ? (lang === 'th' ? 'กำลังโหลดข้อมูลสด…' : 'Loading live data…')
                  : (lang === 'th' ? 'ข้อมูลสดยังไม่พร้อม' : 'Live data unavailable')}
              </div>
            )}
            <h2 className="text-3xl font-bold mb-2">
              {lang === 'th' ? 'ประสิทธิภาพเรียลไทม์' : 'Real-Time Performance'}
            </h2>
            <p className="text-gray-400">
              {liveStats || !statsLoaded
                ? (lang === 'th' ? 'ข้อมูลสดจากบอทเทรดแบบ paper' : 'Live data from the paper-trading bots')
                : (lang === 'th' ? 'ดึงข้อมูลบอทไม่ได้ตอนนี้ ตัวเลขด้านล่างจึงยังไม่ทราบ' : 'Bot data cannot be fetched right now, so the figures below are unknown')}
            </p>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
            {[
              {
                label: lang === 'th' ? 'Grid P&L' : 'Grid P&L',
                value: liveStats?.paperPnl != null ? `$${liveStats.paperPnl.toFixed(2)}` : '—',
                color: liveStats?.paperPnl == null ? 'text-gray-400' : liveStats.paperPnl >= 0 ? 'text-green-400' : 'text-red-400',
              },
              {
                label: lang === 'th' ? 'Grid Trades' : 'Grid Trades',
                value: liveStats?.paperTrades != null ? String(liveStats.paperTrades) : '—',
                color: 'text-purple-400',
              },
              {
                label: lang === 'th' ? 'Poly P&L' : 'Poly P&L',
                value: liveStats?.polyPnl != null ? `$${liveStats.polyPnl.toFixed(2)}` : '—',
                color: liveStats?.polyPnl == null ? 'text-gray-400' : liveStats.polyPnl >= 0 ? 'text-green-400' : 'text-red-400',
              },
              {
                label: lang === 'th' ? 'Poly Trades' : 'Poly Trades',
                value: liveStats?.polyTrades != null ? String(liveStats.polyTrades) : '—',
                color: 'text-blue-400',
              },
              {
                label: lang === 'th' ? 'Arb Scans' : 'Arb Scans',
                value: liveStats?.arbScans != null ? String(liveStats.arbScans) : '—',
                color: 'text-amber-400',
              },
              {
                label: lang === 'th' ? 'Bots Active' : 'Bots Active',
                value: liveStats?.botsRunning != null ? `${liveStats.botsRunning}/3` : '—',
                color: 'text-emerald-400',
              },
            ].map((stat) => (
              <div
                key={stat.label}
                className="bg-slate-800/60 border border-slate-700 rounded-xl p-4 text-center hover:border-purple-500/40 transition"
              >
                <div className={`text-2xl font-bold ${stat.color}`}>{stat.value}</div>
                <div className="text-gray-400 text-xs mt-1 uppercase tracking-wider">{stat.label}</div>
              </div>
            ))}
          </div>
        </div>
      </section>
      )}

      {/* ── Features ───────────────────────────────────────────────────────── */}
      <section id="features" className="scroll-mt-16 py-16 md:py-24 px-6 bg-slate-900/50">
        <div className="max-w-7xl mx-auto">
          <div className="text-center mb-10 md:mb-16">
            <h2 className="text-4xl font-bold mb-4">{t(lang, 'features_title')}</h2>
            <p className="text-gray-400 text-lg">{t(lang, 'features_subtitle')}</p>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 md:gap-8">
            {features.map((feature) => (
              <div
                key={feature.title}
                className="bg-slate-800/50 border border-slate-700 rounded-2xl p-6 hover:border-purple-500/50 transition group"
              >
                <div className="w-12 h-12 bg-purple-600/20 rounded-xl flex items-center justify-center text-purple-400 mb-4 group-hover:bg-purple-600/30 transition">
                  {feature.icon}
                </div>
                <h3 className="text-lg font-semibold mb-2">{feature.title}</h3>
                <p className="text-gray-400 text-sm leading-relaxed">{feature.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── Contact ────────────────────────────────────────────────────────── */}
      <section id="contact" className="scroll-mt-16 py-16 md:py-24 px-6">
        <div className="max-w-2xl mx-auto text-center">
          <h2 className="text-4xl font-bold mb-4">{t(lang, 'contact_title')}</h2>
          <p className="text-gray-400 text-lg mb-8">{t(lang, 'contact_subtitle')}</p>
          <a
            href={`https://bookchaowalit.com/${lang === 'th' ? 'th' : 'en'}/contact`}
            className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl bg-purple-600 px-8 py-3 font-semibold text-white transition hover:bg-purple-700"
          >
            {t(lang, 'contact_cta')}
            <ChevronRight aria-hidden="true" className="w-5 h-5" />
          </a>
        </div>
      </section>
      </main>

      {/* ── Footer ─────────────────────────────────────────────────────────── */}
      <footer className="border-t border-slate-800 py-12 px-6">
        <div className="max-w-7xl mx-auto">
          <div className="grid grid-cols-1 md:grid-cols-4 gap-8 mb-8">
            {/* Brand */}
            <div className="md:col-span-2">
              <div className="flex items-center gap-2 mb-4">
                <TrendingUp className="w-6 h-6 text-purple-500" />
                <span className="text-lg font-bold">TradeBot Pro</span>
              </div>
              <p className="text-gray-400 text-sm leading-relaxed max-w-xs">
                {t(lang, 'footer_desc')}
              </p>
              <div className="flex gap-4 mt-4">
                <a href={REPO_URL} aria-label="GitHub" className="-m-3 inline-flex h-11 w-11 items-center justify-center text-gray-400 hover:text-white transition">
                  <Github className="w-5 h-5" />
                </a>
              </div>
            </div>

            {/* Product links */}
            <div>
              <h4 className="text-white font-semibold mb-4">{t(lang, 'footer_product')}</h4>
              <ul className="text-gray-400 text-sm md:space-y-2">
                <li><a href="#features" className="inline-flex min-h-[44px] min-w-[44px] items-center md:min-h-[24px] hover:text-white transition">{t(lang, 'nav_features')}</a></li>
                {hosted && <li>
                  <Link href={`/${lang}/dashboard`} className="inline-flex min-h-[44px] min-w-[44px] items-center md:min-h-[24px] hover:text-white transition">
                    Dashboard
                  </Link>
                </li>}
              </ul>
            </div>

            {/* Company links */}
            <div>
              <h4 className="text-white font-semibold mb-4">{t(lang, 'nav_contact')}</h4>
              <ul className="text-gray-400 text-sm md:space-y-2">
                <li><a href="#contact" className="inline-flex min-h-[44px] min-w-[44px] items-center md:min-h-[24px] hover:text-white transition">{t(lang, 'nav_contact')}</a></li>
                <li><a href="https://bookchaowalit.com/privacy" className="inline-flex min-h-[44px] min-w-[44px] items-center md:min-h-[24px] hover:text-white transition">{lang === 'th' ? 'ความเป็นส่วนตัว' : 'Privacy'}</a></li>
                <li><a href="https://monitor.bookchaowalit.com/" className="inline-flex min-h-[44px] min-w-[44px] items-center md:min-h-[24px] hover:text-white transition">{lang === 'th' ? 'สถานะระบบ' : 'Status'}</a></li>
                {hosted && <li>
                  <button onClick={() => setLoginOpen(true)} className="inline-flex min-h-[44px] min-w-[44px] items-center md:min-h-[24px] hover:text-white transition">
                    {t(lang, 'nav_login')}
                  </button>
                </li>}
              </ul>
            </div>
          </div>

          <div className="border-t border-slate-800 pt-8 text-center text-gray-400 text-sm">
            {t(lang, 'footer_rights')}
          </div>
        </div>
      </footer>

      {/* ── Login Modal ────────────────────────────────────────────────────── */}
      {hosted && <LoginModal
        isOpen={loginOpen}
        onClose={() => setLoginOpen(false)}
        onLoginSuccess={() => setIsLoggedIn(true)}
      />}
    </div>
  );
}
