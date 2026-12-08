"use client";

import React, { useState } from "react";

export default function Mascot({ size = 240 }: { size?: number }) {
  const [src, setSrc] = useState("/skept-owl.png");
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt="Skept owl mascot"
      width={size}
      height={size}
      onError={() => setSrc("/skept-owl.svg")}
      style={{ width: size, height: size, objectFit: "contain" }}
    />
  );
}