"use client";

import { useCallback, useEffect, useState } from "react";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import EmptyState from "@/components/ui/EmptyState";
import Badge from "@/components/ui/Badge";
import {
  getOnboardingStatus,
  syncModels,
  type OnboardingStatus,
  type OnboardingStep,
} from "@/lib/onboarding";

export interface ModelOnboardingProps {
  className?: string;
}

const ENV_VARS = ["OPENCODE_BASE_URL", "OPENCODE_API_KEY"];

export default function ModelOnboarding({ className }: ModelOnboardingProps) {
  const [status, setStatus] = useState<OnboardingStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [syncResult, setSyncResult] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const s = await getOnboardingStatus();
      setStatus(s);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load onboarding status");
      setStatus(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleSync = useCallback(async () => {
    setSyncing(true);
    setSyncResult(null);
    setError(null);
    try {
      const res = await syncModels();
      setSyncResult(`Discovered ${res.discovered ?? 0} model(s).`);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Sync failed");
    } finally {
      setSyncing(false);
    }
  }, [load]);

  const steps: OnboardingStep[] = status?.steps ?? [];
  const discoverAvailable = status?.discover_available ?? false;

  return (
    <Card className={className}>
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-lg font-semibold">Model onboarding</h3>
        {status && (
          <Badge>{status.next_action}</Badge>
        )}
      </div>

      {loading && <p className="text-sm text-[var(--text-secondary)]">Loading onboarding status…</p>}

      {error && (
        <div className="mb-4 text-sm text-red-600">{error}</div>
      )}

      {!discoverAvailable && (
        <EmptyState
          title="Discovery not available"
          description={`Set ${ENV_VARS.join(" and ")} in the environment to enable model discovery. No values are shown here.`}
        />
      )}

      {steps.length > 0 && (
        <ol className="space-y-3 mb-4">
          {steps.map((step) => (
            <li key={step.id} className="flex items-start gap-3">
              <span
                className={`mt-0.5 inline-flex h-5 w-5 items-center justify-center rounded-full text-xs font-bold ${
                  step.done ? "bg-[var(--success)] text-[var(--on-accent)]" : "bg-[var(--panel-2)] text-[var(--text-secondary)]"
                }`}
              >
                {step.done ? "✓" : "•"}
              </span>
              <div>
                <div className="font-medium">{step.label}</div>
                <div className="text-xs text-[var(--text-secondary)]">{step.detail}</div>
              </div>
            </li>
          ))}
        </ol>
      )}

      {status && (
        <div className="grid grid-cols-2 gap-2 text-xs text-[var(--text-secondary)] mb-4">
          <div>Providers: {status.providers_configured} ({status.providers_enabled} enabled)</div>
          <div>Models: {status.models_registered}</div>
          <div>Verified: {status.verified_models}</div>
          <div>Benchmarked: {status.benchmarked_models}</div>
        </div>
      )}

      {syncResult && <div className="mb-3 text-sm text-[var(--success)]">{syncResult}</div>}

      <Button onClick={handleSync} disabled={syncing || !discoverAvailable}>
        {syncing ? "Syncing…" : "Sync models"}
      </Button>
    </Card>
  );
}

export { ModelOnboarding };