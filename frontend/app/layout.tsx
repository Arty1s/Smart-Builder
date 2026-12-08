import type { Metadata } from "next";
import "./globals.css";
import { AuthProvider } from "@/lib/auth";
import Sidebar from "@/components/layout/Sidebar";

export const metadata: Metadata = {
  title: "AI Orchestrator",
  description: "Intelligent AI orchestration platform",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen flex bg-gray-950 text-gray-100">
        <AuthProvider>
          <Sidebar />
          <main className="flex-1 overflow-auto p-6">{children}</main>
        </AuthProvider>
      </body>
    </html>
  );
}