import "./globals.css";
import type { Metadata, Viewport } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "MarketMind — live market data, analysed by AI",
  description: "Ask an open-weight AI agent about live market data from many APIs.",
};
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#0b0f14" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="top">
          <div className="wrap">
            <Link href="/" className="logo"><i /> MarketMind</Link>
            <nav className="nav">
              <Link href="/">Plans</Link>
              <Link href="/demo">Demo</Link>
              <Link href="/settings">Settings</Link>
            </nav>
          </div>
        </header>
        {children}
      </body>
    </html>
  );
}
