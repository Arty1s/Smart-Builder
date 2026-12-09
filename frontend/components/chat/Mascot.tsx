"use client";

import React, { useState } from "react";

export default function Mascot({ size = 240, alt = "Skept owl mascot" }: { size?: number; alt?: string }) {
  const [src, setSrc] = useState("/skept-owl.png");
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt={alt}
      width={size}
      height={size}
      onError={() => setSrc("/skept-owl.svg")}
      style={{ width: size, height: size, objectFit: "contain" }}
    />
  );
}