"use client";

import React from "react";
import Select from "@/components/ui/Select";
import Input from "@/components/ui/Input";

const modeOptions = [
  { value: "SINGLE", label: "Single" },
  { value: "SAME_MODEL_MULTI", label: "Same model multi" },
  { value: "MULTI_MODEL_MULTI", label: "Multi model multi" },
  { value: "AUTO", label: "Auto" },
];

const profileOptions = [
  { value: "ECONOMY", label: "Economy" },
  { value: "BALANCED", label: "Balanced" },
  { value: "QUALITY", label: "Quality" },
  { value: "SPEED", label: "Speed" },
];

const routingPolicyOptions = [
  { value: "auto", label: "Auto" },
  { value: "efficiency", label: "Efficiency" },
  { value: "quality", label: "Quality" },
  { value: "speed", label: "Speed" },
  { value: "manual", label: "Manual" },
];

export default function Selectors({
  mode,
  profile,
  routingPolicy = "auto",
  manualModel = "",
  onMode,
  onProfile,
  onRoutingPolicy,
  onManualModel,
}: {
  mode: string;
  profile: string;
  routingPolicy?: string;
  manualModel?: string;
  onMode: (v: string) => void;
  onProfile: (v: string) => void;
  onRoutingPolicy?: (v: string) => void;
  onManualModel?: (v: string) => void;
}) {
  const isManual = String(routingPolicy || "").toLowerCase() === "manual";
  return (
    <div className="flex flex-wrap gap-2 items-center">
      <Select options={modeOptions} value={mode} onChange={(e) => onMode(e.target.value)} />
      <Select options={profileOptions} value={profile} onChange={(e) => onProfile(e.target.value)} />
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
