import React from "react";

export default function Card({ className = "", children }: { className?: string; children: React.ReactNode }) {
  return (
    <div className={`bg-gray-900 border border-gray-800 rounded-lg p-4 ${className}`}>{children}</div>
  );
}