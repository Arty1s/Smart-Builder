import type { Metadata } from "next";
import "./globals.css";
import { AuthProvider } from "@/lib/auth";
import { ThemeProvider } from "@/lib/theme";
import Sidebar from "@/components/layout/Sidebar";
import MainColumn from "@/components/layout/MainColumn";

export const metadata: Metadata = {
  title: "Skept",
  description: "We challenge your blind loyalty towards AIs.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning className="dark">
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var t=localStorage.getItem('theme');if(t==='light'||t==='dark'||t==='system'){var r=t==='system'?(window.matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'):t;document.documentElement.classList.remove('light','dark');document.documentElement.classList.add(r);document.documentElement.style.colorScheme=r;}}catch(e){}})();`,
          }}
        />
      </head>
      <body className="min-h-screen flex bg-[var(--bg)] text-[var(--text)]">
        <ThemeProvider defaultTheme="dark">
          <AuthProvider>
            <Sidebar />
            <MainColumn>{children}</MainColumn>
          </AuthProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}