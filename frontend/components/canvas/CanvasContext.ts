"use client";

import { createContext } from "react";

/** Lets a code block in a chat open itself in the canvas next to it. */
export const CanvasContext = createContext<((source: string) => void) | null>(null);
