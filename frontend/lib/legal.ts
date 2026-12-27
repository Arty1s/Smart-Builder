/**
 * Facts the legal pages share. There is no registered company yet: when there
 * is, set `entity`, `governingLaw` and `email`, and the pages pick them up.
 */
export const LEGAL = {
  /** Registered legal entity, e.g. "Skept Ltd". */
  entity: "",
  /** Country whose law governs the terms, e.g. "Pakistan". */
  governingLaw: "",
  /** Public contact address for privacy and legal requests. */
  email: "",
};

/** Bump a document's version and date whenever its text changes. */
export const LEGAL_DOCS = {
  terms: {
    href: "/terms",
    title: "Terms of service",
    summary: "The rules for using Skept, what we're responsible for and what you are.",
    version: "0.2",
    updated: "27 December 2026",
  },
  privacy: {
    href: "/privacy",
    title: "Privacy policy",
    summary: "What we collect, why, which AI providers see your prompts, and how to get your data removed.",
    version: "0.2",
    updated: "27 December 2026",
  },
  cookies: {
    href: "/cookies",
    title: "Cookie notice",
    summary: "Every cookie and browser setting Skept stores, by name. There are no tracking cookies.",
    version: "0.1",
    updated: "27 December 2026",
  },
} as const;

export type LegalDocKey = keyof typeof LEGAL_DOCS;
