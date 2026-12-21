"use client";

import React, { createContext, useContext, useEffect, useRef, useState } from "react";
import { usePathname } from "next/navigation";
import { api } from "./api";
import type { User } from "./types";

type AuthContextType = {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, fullName?: string) => Promise<void>;
  logout: () => void;
  refresh: (force?: boolean) => Promise<User | null>;
};

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "/";
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const lastCheckRef = useRef(0);

  const isPublic =
    pathname === "/" ||
    pathname.startsWith("/pricing") ||
    pathname.startsWith("/faq") ||
    pathname.startsWith("/login") ||
    pathname.startsWith("/terms") ||
    pathname.startsWith("/privacy");

  const refresh = async (force = false): Promise<User | null> => {
    if (isPublic) {
      setLoading(false);
      return null;
    }
    const now = Date.now();
    if (!force && now - lastCheckRef.current < 60000) {
      setLoading(false);
      return user;
    }
    try {
      const me = await api.get<User>("/auth/me");
      setUser(me);
      lastCheckRef.current = Date.now();
      return me;
    } catch (e) {
      setUser(null);
      lastCheckRef.current = Date.now();
      throw e;
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    refresh().catch(() => {
      // ignore
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pathname]);

  const login = async (email: string, password: string) => {
    await api.post("/auth/login", { email, password });
    await refresh(true);
    // ensure user populated; refresh throws on failure already
  };

  const register = async (email: string, password: string, fullName?: string) => {
    await api.post("/auth/register", { email, password, full_name: fullName });
    await login(email, password);
  };

  const logout = () => {
    setUser(null);
    api.post("/auth/logout").catch(() => {
      // ignore
    });
  };

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout, refresh }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}