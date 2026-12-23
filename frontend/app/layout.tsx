import type { Metadata } from "next";
import { Onest } from "next/font/google";
import "./globals.css";

const onest = Onest({ variable: "--font-onest", subsets: ["latin", "latin-ext"] });

export const metadata: Metadata = {
  title: "Coala",
  description: "Zaplanuj podróż w rozmowie: loty, noclegi i ceny w jednym miejscu",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="pl" className={`${onest.variable} antialiased`}>
      <body>{children}</body>
    </html>
  );
}
