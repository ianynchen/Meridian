import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import { Nav } from "./Nav";
import { TelemetryStart } from "./TelemetryStart";

export const metadata: Metadata = {
  title: "Meridian",
  description: "The document pipeline and portal.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <TelemetryStart />
        <Nav />
        {children}
      </body>
    </html>
  );
}
