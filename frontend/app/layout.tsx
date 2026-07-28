import type { Metadata } from "next";
import { Archivo, JetBrains_Mono } from "next/font/google";
import "./globals.css";

/**
 * Two families, and the second one only for machine-ish text.
 *
 * Archivo is a working grotesque — square-ish, slightly narrow, with enough
 * character in the numerals and the `a` to not read as a system default.
 * Weight and size carry the hierarchy; there is no display face, because a
 * third one is how an interface starts looking assembled rather than designed.
 */
const archivo = Archivo({
  variable: "--font-archivo",
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
});

/**
 * For labels, session ids and anything the machine is reporting about itself.
 * A monospace belongs here on the merits: this thing talks people through
 * software, and it should sound like it comes from that world.
 */
const jetbrainsMono = JetBrains_Mono({
  variable: "--font-jetbrains-mono",
  subsets: ["latin"],
  weight: ["400", "500"],
});

export const metadata: Metadata = {
  title: "Vera",
  description:
    "Vera ve tu pantalla y te dice qué hacer. Háblale mientras trabajas, comparte lo que tienes delante y te guía paso a paso, en voz alta.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="es"
      className={`${archivo.variable} ${jetbrainsMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
