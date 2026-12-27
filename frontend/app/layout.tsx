import type { Metadata, Viewport } from "next";
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "./globals.css";
import "./app.css";
import { AuthProvider } from "@/lib/auth";
import { ThemeProvider } from "@/lib/theme";
import AppShell from "@/components/layout/AppShell";

export const metadata: Metadata = {
  title: { default: "Skept", template: "%s · Skept" },
  description: "We challenge your blind loyalty towards AIs. One workspace that picks the right model for every task.",
};

export const viewport: Viewport = {
  themeColor: "#070b14",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning className="dark" style={{ colorScheme: "dark" }}>
      <body className="min-h-screen flex bg-[var(--bg)] text-[var(--text)]">
        <ThemeProvider defaultTheme="dark">
          <AuthProvider>
            <AppShell>{children}</AppShell>
          </AuthProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
