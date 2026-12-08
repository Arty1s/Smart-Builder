import React from "react";

type Props = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger";
};

export default function Button({ variant = "primary", className = "", ...props }: Props) {
  const base = "px-3 py-2 rounded-md text-sm font-medium transition disabled:opacity-50";
  const variants: Record<string, string> = {
    primary: "bg-indigo-600 hover:bg-indigo-500 text-white",
    secondary: "bg-gray-700 hover:bg-gray-600 text-gray-100",
    danger: "bg-red-600 hover:bg-red-500 text-white",
  };
  return <button className={`${base} ${variants[variant]} ${className}`} {...props} />;
}