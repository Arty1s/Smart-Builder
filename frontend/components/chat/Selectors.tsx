"use client";

import Select from "@/components/ui/Select";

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

export default function Selectors({
  mode,
  profile,
  onMode,
  onProfile,
}: {
  mode: string;
  profile: string;
  onMode: (v: string) => void;
  onProfile: (v: string) => void;
}) {
  return (
    <div className="flex gap-2">
      <Select options={modeOptions} value={mode} onChange={(e) => onMode(e.target.value)} />
      <Select options={profileOptions} value={profile} onChange={(e) => onProfile(e.target.value)} />
    </div>
  );
}