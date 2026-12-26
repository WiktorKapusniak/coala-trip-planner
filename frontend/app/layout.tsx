import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import "./globals.css";

const inter = Inter({ variable: "--font-inter", subsets: ["latin", "latin-ext"], axes: ["opsz"] });

export const metadata: Metadata = {
  title: "Coala",
  description: "Zaplanuj podróż w rozmowie: loty, noclegi i ceny w jednym miejscu",
};

export const viewport: Viewport = {
  // The page goes under the clock and the home bar of a phone, and keeps clear of them itself.
  viewportFit: "cover",
  // The keyboard makes the page shorter, so the message box stays above it.
  interactiveWidget: "resizes-content",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="pl" className={`${inter.variable} antialiased`}>
      <body>{children}</body>
    </html>
  );
}
