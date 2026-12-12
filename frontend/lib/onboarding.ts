import { api } from "./api";

export interface OnboardingStep {
  id: string;
  label: string;
  done: boolean;
  detail: string;
}

export interface OnboardingStatus {
  providers_configured: number;
  providers_enabled: number;
  models_registered: number;
  verified_models: number;
  benchmarked_models: number;
  steps: OnboardingStep[];
  next_action: string;
  discover_available: boolean;
}

export interface ProviderModelDiscovery {
  id?: number | string | null;
  name?: string | null;
  context_window?: number | null;
  max_output_tokens?: number | null;
  supports_tools?: boolean | null;
  supports_streaming?: boolean | null;
  capabilities?: string[] | null;
  pricing?: unknown;
}

export const getOnboardingStatus = () =>
  api.get<OnboardingStatus>("/onboarding/status");

export const fetchOnboardingStatus = getOnboardingStatus;

export const getProviderModels = (providerId: number | string) =>
  api.get<ProviderModelDiscovery[]>(`/onboarding/providers/${providerId}/models`);

export const listProviderModels = getProviderModels;
export const discoverProviderModels = getProviderModels;

export const syncOnboardingModels = (providerId?: number | string) =>
  api.post<{ status: string; discovered: number; errors?: string[] }>(
    providerId ? `/onboarding/sync?provider_id=${encodeURIComponent(String(providerId))}` : "/onboarding/sync"
  );

export const syncModels = syncOnboardingModels;
export const runOnboardingSync = syncOnboardingModels;
export const syncOnboarding = syncOnboardingModels;