import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "OmniServe Hybrid RAG",
  description: "Search and chat with your indexed knowledge base.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
