"use client";

import React, { createContext, useContext, useEffect } from "react";

/**
 * Skept is dark-only. The provider and hook keep their old shape so existing
 * callers compile, but the theme is always "dark" and setTheme is a no-op.
 */
export type Theme = "light" | "dark" | "system";
type ResolvedTheme = "light" | "dark";

interface ThemeContextValue {
  theme: Theme;
  resolvedTheme: ResolvedTheme;
  setTheme: (theme: Theme) => void;
}

const VALUE: ThemeContextValue = { theme: "dark", resolvedTheme: "dark", setTheme: () => {} };
const ThemeContext = createContext<ThemeContextValue>(VALUE);

export function ThemeProvider({ children }: { children: React.ReactNode; defaultTheme?: Theme }) {
  useEffect(() => {
    const root = document.documentElement;
    root.classList.remove("light");
    root.classList.add("dark");
    root.style.colorScheme = "dark";
    try {
      localStorage.removeItem("theme");
    } catch {
      // ignore
    }
  }, []);
  return <ThemeContext.Provider value={VALUE}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  return useContext(ThemeContext);
}
