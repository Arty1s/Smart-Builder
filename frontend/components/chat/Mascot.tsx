"use client";

import React, { useState } from "react";

const PNG_MISSING_KEY = "skept:mascot_png_missing";

export default function Mascot({ size = 240, alt = "Skept owl mascot" }: { size?: number; alt?: string }) {
  // The official 3D PNG is optional (owner drop-in). Probe it once per
  // session: after a 404 we fall back to the SVG without re-requesting, so the
  // console/network stays clean until the asset exists.
  const [src, setSrc] = useState(() => {
    if (typeof window === "undefined") return "/skept-owl.svg";
    try {
      return sessionStorage.getItem(PNG_MISSING_KEY) === "1" ? "/skept-owl.svg" : "/skept-owl.png";
    } catch {
      return "/skept-owl.png";
    }
  });
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt={alt}
      width={size}
      height={size}
      onError={() => {
        try {
          sessionStorage.setItem(PNG_MISSING_KEY, "1");
        } catch {
          /* ignore */
        }
        if (src !== "/skept-owl.svg") setSrc("/skept-owl.svg");
      }}
      style={{ width: size, height: size, objectFit: "contain" }}
    />
  );
}