import React from "react";

/**
 * Skept's owl mascot (the owner's turnaround sheet, cut out to transparent
 * WebP in /public/brand).
 *
 * - `head`: square close-up, used for logos, avatars and small spots.
 * - `full`: full-body front view, used for heroes and empty states.
 *
 * `size` is the rendered height in px. By default anything 64px or smaller
 * uses the head, larger sizes use the full body.
 */
export default function Mascot({
  size = 240,
  alt = "Skept owl mascot",
  variant,
  className = "",
  priority = false,
}: {
  size?: number;
  alt?: string;
  variant?: "head" | "full";
  className?: string;
  priority?: boolean;
}) {
  const v = variant ?? (size <= 64 ? "head" : "full");
  const src = v === "head" ? "/brand/owl-head.webp" : "/brand/owl-full.webp";
  // Full-body art is 472x826 (portrait); the head is square.
  const width = v === "head" ? size : Math.round(size * (472 / 826));
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt={alt}
      width={width}
      height={size}
      draggable={false}
      loading={priority ? "eager" : "lazy"}
      decoding="async"
      className={`select-none ${className}`}
      style={{ width, height: size, objectFit: "contain" }}
    />
  );
}
