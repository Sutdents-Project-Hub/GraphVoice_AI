import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "GraphVoice｜數理圖表語音助手",
  description: "以圖像證據、刻度檢查與確定性數值運算，協助非視覺自主查閱數理圖表。",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-Hant-TW">
      <body>{children}</body>
    </html>
  );
}
