/**
 * Self-hosted app fonts (ADR-0007 thai-font). Latin-first stack in app-theme.css: Inter draws Latin,
 * Noto Sans Thai draws Thai. Both are self-hosted: Inter from public/fonts (fonts.css), Noto Sans Thai from ./fonts.
 * Layouts put the variable classes on <html>, not <body>: the :root --font-sans reads these variables.
 */
import { preload } from 'react-dom';
import './fonts.css';
import localFont from 'next/font/local';

export const inter = {
  variable: 'ff-inter',
  preload: ['/fonts/inter-latin.b7d69baf.woff2'],
};

// Noto Sans Thai is a variable font committed under ./fonts (OFL, copied from web-starter), so the
// build does not depend on fetching it from Google Fonts.
export const notoSansThai = localFont({
  src: './fonts/NotoSansThai-Variable.woff2',
  weight: '100 900',
  variable: '--font-noto-sans-thai',
  display: 'swap',
});

/** Class list for <html>: both font variables. */
export const fontClassName = `${inter.variable} ${notoSansThai.variable}`;

/** Asks for the main files before the CSS is read. Call it in the layout with the fonts the page uses. */
export function preloadFonts(...fonts: { readonly preload: readonly string[] }[]) {
  for (const href of fonts.flatMap((font) => font.preload)) {
    preload(href, { as: 'font', type: 'font/woff2', crossOrigin: 'anonymous' });
  }
}
