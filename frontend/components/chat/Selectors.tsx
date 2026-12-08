"use client";

import React from "react";
import Select from "@/components/ui/Select";
import Input from "@/components/ui/Input";

const routingPolicyOptions = [
  { value: "auto", label: "Auto" },
  { value: "efficiency", label: "Efficiency" },
  { value: "quality", label: "Quality" },
  { value: "speed", label: "Speed" },
  { value: "manual", label: "Manual" },
];

export default function Selectors({
  routingPolicy = "auto",
  manualModel = "",
  onRoutingPolicy,
  onManualModel,
  // Legacy props accepted for compatibility; execution strategy is automatic.
  mode,
  profile,
  onMode,
  onProfile,
}: {
  routingPolicy?: string;
  manualModel?: string;
  onRoutingPolicy?: (v: string) => void;
  onManualModel?: (v: string) => void;
  mode?: string;
  profile?: string;
  onMode?: (v: string) => void;
  onProfile?: (v: string) => void;
}) {
  void mode;
  void profile;
  void onMode;
  void onProfile;
  const isManual = String(routingPolicy || "").toLowerCase() === "manual";
  return (
    <div className="flex flex-wrap gap-2 items-center">
      <Select
        options={routingPolicyOptions}
        value={routingPolicy}
        onChange={(e) => onRoutingPolicy?.(e.target.value)}
      />
      {isManual && (
        <Input
          placeholder="Manual model id"
          value={manualModel}
          onChange={(e) => onManualModel?.(e.target.value)}
        />
      )}
    </div>
  );
}
