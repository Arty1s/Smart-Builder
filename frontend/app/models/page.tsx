"use client";

import PageHeader from "@/components/ui/PageHeader";
import { Layers } from "lucide-react";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";
import EmptyState from "@/components/ui/EmptyState";
import Dialog from "@/components/ui/Dialog";
import EvidenceBadge from "@/components/efficiency/EvidenceBadge";
import type { Model, Provider } from "@/lib/types";

function providerBrand(provider?: Provider | null) {
  const name = (provider?.name || "").toLowerCase();
  if (name.includes("anthropic") || name.includes("claude")) return { initial: "A", color: "#d97706" };
  if (name.includes("openai") || name.includes("gpt") || name.includes("codex")) return { initial: "O", color: "#10a37f" };
  if (name.includes("google") || name.includes("gemini")) return { initial: "G", color: "#4285f4" };
  if (name.includes("deepseek")) return { initial: "D", color: "#4d6bfe" };
  return { initial: (provider?.name || "?").charAt(0).toUpperCase() || "?", color: "#6b7280" };
}

function formatContext(ctx?: number | null) {
  if (!ctx) return "Not published";
  if (ctx >= 1000) return `${Math.round(ctx / 1000)}k tokens`;
  return `${ctx} tokens`;
}

function pricingOf(model: Model) {
  const ex = (model.extra || {}) as Record<string, unknown>;
  const input =
    (ex.input_cost_per_1m as number | undefined) ??
    (ex.inputCostPer1M as number | undefined) ??
    ((ex.pricing as any)?.input as number | undefined) ??
    ((model as any).input_cost_per_1m as number | undefined);
  const output =
    (ex.output_cost_per_1m as number | undefined) ??
    (ex.outputCostPer1M as number | undefined) ??
    ((ex.pricing as any)?.output as number | undefined) ??
    ((model as any).output_cost_per_1m as number | undefined);
  if (input == null && output == null) return null;
  return { input, output };
}

function formatPricing(model: Model) {
  const p = pricingOf(model);
  if (!p) return "Not published";
  const inStr = p.input != null ? `$${Number(p.input).toFixed(2)}` : "n/a";
  const outStr = p.output != null ? `$${Number(p.output).toFixed(2)}` : "n/a";
  return `${inStr} / ${outStr} per 1M`;
}

function capabilityDescriptions(model: Model) {
  const caps: string[] = [];
  if (model.supports_tools) caps.push("Writes and edits code");
  if (model.supports_vision) caps.push("Understands images");
  if (model.context_window && model.context_window >= 32000) caps.push("Follows multi-step instructions");
  if (model.context_window && model.context_window >= 100000) caps.push("Handles long documents");
  if (caps.length === 0) caps.push("Generates text");
  return caps;
}

function modalities(model: Model) {
  const chips = ["Text"];
  if (model.supports_vision) chips.push("Images");
  if (model.supports_tools) chips.push("Tools");
  return chips;
}

function isAvailable(model: Model, provider?: Provider | null) {
  return !!model.is_enabled && !!provider?.is_healthy;
}

function hasVerificationDate(model: Model, provider?: Provider | null) {
  const ex = (model.extra || {}) as Record<string, unknown>;
  const pex = (provider?.extra || {}) as Record<string, unknown>;
  return !!(
    (model as any).verification_date ||
    ex.verification_date ||
    pex.verification_date
  );
}

function isMock(model: Model, provider?: Provider | null) {
  const ex = (model.extra || {}) as Record<string, unknown>;
  const pex = (provider?.extra || {}) as Record<string, unknown>;
  return !!(
    (model as any).is_mock ||
    provider?.is_mock ||
    ex.is_mock ||
    pex.is_mock
  );
}

function evidenceForModel(model: Model, provider?: Provider | null) {
  if (isMock(model, provider)) return "SIMULATED";
  if (!hasVerificationDate(model, provider)) return "UNVERIFIED";
  if (model.is_verified) return "MEASURED";
  if (model.context_window != null || model.supports_tools || model.supports_vision) return "DECLARED";
  return "UNKNOWN";
}

export default function ModelsPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [models, setModels] = useState<Model[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [q, setQ] = useState("");
  const [providerFilter, setProviderFilter] = useState<string>("all");
  const [capFilter, setCapFilter] = useState<string>("all");
  const [compare, setCompare] = useState<number[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [detailModel, setDetailModel] = useState<Model | null>(null);
  const [showLegend, setShowLegend] = useState(false);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = async () => {
    try {
      const [ms, ps] = await Promise.all([
        api.get<Model[]>("/models"),
        api.get<Provider[]>("/providers"),
      ]);
      setModels(ms || []);
      setProviders(ps || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load models");
    }
  };

  useEffect(() => {
    if (user) load();
  }, [user]);

  const providerFor = (id: number) => providers.find((p) => p.id === id) || null;
  const providerName = (id: number) => providers.find((p) => p.id === id)?.name ?? `#${id}`;

  const filtered = models.filter((m) => {
    if (q && !`${m.display_name || m.name} ${m.name}`.toLowerCase().includes(q.toLowerCase())) return false;
    if (providerFilter !== "all" && String(m.provider_id) !== providerFilter) return false;
    if (capFilter === "tools" && !m.supports_tools) return false;
    if (capFilter === "vision" && !m.supports_vision) return false;
    if (capFilter === "longctx" && !(m.context_window && m.context_window >= 100000)) return false;
    return true;
  });

  const toggleCompare = (id: number) => {
    setCompare((prev) => {
      if (prev.includes(id)) return prev.filter((x) => x !== id);
      if (prev.length >= 3) return prev;
      return [...prev, id];
    });
  };

  const comparedModels = compare.map((id) => models.find((m) => m.id === id)).filter(Boolean) as Model[];

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  const detailProvider = detailModel ? providerFor(detailModel.provider_id) : null;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Explore models"
        description="Every model Skept can route to, with capabilities, context size and pricing. Compare up to three side by side."
        icon={<Layers size={20} />}
      />
      {error && <div className="text-sm text-red-600 dark:text-red-400">{error}</div>}

      <Card className="space-y-3">
        <div className="flex flex-wrap gap-2">
          <Input placeholder="Search models..." value={q} onChange={(e) => setQ(e.target.value)} className="flex-1 min-w-[200px]" />
          <select
            className="bg-[var(--hover)] border border-[var(--border)] rounded-md px-3 py-2 text-sm"
            value={providerFilter}
            onChange={(e) => setProviderFilter(e.target.value)}
          >
            <option value="all">All providers</option>
            {providers.map((p) => (
              <option key={p.id} value={String(p.id)}>{p.name}</option>
            ))}
          </select>
          <select
            className="bg-[var(--hover)] border border-[var(--border)] rounded-md px-3 py-2 text-sm"
            value={capFilter}
            onChange={(e) => setCapFilter(e.target.value)}
          >
            <option value="all">All capabilities</option>
            <option value="tools">Tools</option>
            <option value="vision">Vision</option>
            <option value="longctx">Long context (≥100k)</option>
          </select>
        </div>
      </Card>

      <div className="flex items-center gap-2">
        <Button variant="secondary" size="sm" onClick={() => setShowLegend((v) => !v)}>What do these mean?</Button>
        {showLegend && (
          <Card className="text-xs space-y-1 max-w-md">
            <div><strong>MEASURED:</strong> Verified with real data.</div>
            <div><strong>DECLARED:</strong> Stated by provider, not verified.</div>
            <div><strong>PROVISIONAL:</strong> Temporary estimate.</div>
            <div><strong>SIMULATED:</strong> Mock data, not real spend.</div>
            <div><strong>UNKNOWN:</strong> No evidence available.</div>
          </Card>
        )}
      </div>

      <Card>
        <h2 className="font-semibold mb-2">Catalog ({filtered.length})</h2>
        {filtered.length === 0 ? (
          <EmptyState title="No models match" description="Try different filters or register models in the admin panel." mascot />
        ) : (
          <div className="space-y-3">
            {filtered.map((m) => {
              const provider = providerFor(m.provider_id);
              const brand = providerBrand(provider);
              const available = isAvailable(m, provider);
              return (
                <div key={m.id} className="flex items-start justify-between border-b border-[var(--border)] py-3 text-sm gap-3">
                  <div className="flex items-start gap-3 flex-1">
                    <div
                      className="w-10 h-10 rounded-md flex items-center justify-center text-white font-semibold shrink-0"
                      style={{ backgroundColor: brand.color }}
                    >
                      {brand.initial}
                    </div>
                    <div className="space-y-1 flex-1">
                      <div className="font-medium">{m.display_name || m.name}</div>
                      <div className="text-xs text-[var(--text-secondary)]">{providerName(m.provider_id)}</div>
                      <div className="text-xs text-[var(--text)]">{capabilityDescriptions(m).join(" · ")}</div>
                      <div className="text-xs text-[var(--text-secondary)]">Context: {formatContext(m.context_window)}</div>
                      <div className="text-xs text-[var(--text-secondary)]">Pricing: {formatPricing(m)}</div>
                      <div className="flex flex-wrap gap-1 mt-1">
                        {modalities(m).map((chip) => (
                          <span key={chip} className="text-[10px] px-1.5 py-0.5 rounded border border-[var(--border)] text-[var(--text)]">{chip}</span>
                        ))}
                      </div>
                      <div className="flex gap-1 mt-1">
                        <EvidenceBadge evidence={evidenceForModel(m, provider)} />
                      </div>
                    </div>
                  </div>
                  <div className="flex flex-col items-end gap-2">
                    <span className={`text-xs ${available ? "text-emerald-600 dark:text-emerald-400" : "text-[var(--muted)]"}`}>
                      {available ? "Available" : "Unavailable"}
                    </span>
                    <Button variant="secondary" onClick={() => setDetailModel(m)}>Details</Button>
                    <label className="text-xs text-[var(--text-secondary)]">
                      <input
                        type="checkbox"
                        checked={compare.includes(m.id)}
                        onChange={() => toggleCompare(m.id)}
                        className="mr-1"
                      />
                      compare
                    </label>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Compare ({comparedModels.length}/3)</h2>
        {comparedModels.length < 2 ? (
          <EmptyState title="Select 2-3 models to compare" description="Use the compare checkboxes above." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-[var(--text-secondary)]">
                  <th className="py-2">Attribute</th>
                  {comparedModels.map((m) => (
                    <th key={m.id}>{m.display_name || m.name}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {[
                  ["Capability", (m: Model) => capabilityDescriptions(m).join(", ")],
                  ["Context window", (m: Model) => formatContext(m.context_window)],
                  ["Price (in/out)", (m: Model) => formatPricing(m)],
                  ["Tools", (m: Model) => (m.supports_tools ? "Supported" : "Not supported")],
                  ["Availability", (m: Model) => (isAvailable(m, providerFor(m.provider_id)) ? "Available" : "Unavailable")],
                ].map(([label, fn]) => (
                  <tr key={String(label)} className="border-t border-[var(--border)]">
                    <td className="py-2 font-medium">{String(label)}</td>
                    {comparedModels.map((m) => (
                      <td key={m.id}>{(fn as (m: Model) => any)(m)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Dialog open={!!detailModel} onClose={() => setDetailModel(null)} title={detailModel ? (detailModel.display_name || detailModel.name) : ""}>
        {detailModel && (
          <div className="space-y-2">
            <div className="flex items-center gap-2">
              <div
                className="w-8 h-8 rounded-md flex items-center justify-center text-white font-semibold"
                style={{ backgroundColor: providerBrand(detailProvider).color }}
              >
                {providerBrand(detailProvider).initial}
              </div>
              <div className="text-xs text-[var(--text-secondary)]">{providerName(detailModel.provider_id)}</div>
            </div>
            <div>
              <div className="text-xs text-[var(--text-secondary)]">Capability</div>
              <div>{capabilityDescriptions(detailModel).join(", ")}</div>
            </div>
            <div className="flex items-center justify-between">
              <div>
                <div className="text-xs text-[var(--text-secondary)]">Context window</div>
                <div>{formatContext(detailModel.context_window)}</div>
              </div>
              <EvidenceBadge evidence={evidenceForModel(detailModel, detailProvider)} />
            </div>
            <div className="flex items-center justify-between">
              <div>
                <div className="text-xs text-[var(--text-secondary)]">Tools</div>
                <div>{detailModel.supports_tools ? "Supported" : "Not supported"}</div>
              </div>
              <EvidenceBadge evidence={detailModel.supports_tools ? evidenceForModel(detailModel, detailProvider) : "UNKNOWN"} />
            </div>
            <div>
              <div className="text-xs text-[var(--text-secondary)]">Modalities</div>
              <div className="flex gap-1">
                {modalities(detailModel).map((chip) => (
                  <span key={chip} className="text-[10px] px-1.5 py-0.5 rounded border border-[var(--border)] text-[var(--text)]">{chip}</span>
                ))}
              </div>
            </div>
            <div className="flex items-center justify-between">
              <div>
                <div className="text-xs text-[var(--text-secondary)]">Pricing</div>
                <div>{formatPricing(detailModel)}</div>
              </div>
              <EvidenceBadge evidence={pricingOf(detailModel) ? "DECLARED" : "UNKNOWN"} />
            </div>
            <div className="flex items-center justify-between">
              <div>
                <div className="text-xs text-[var(--text-secondary)]">Availability</div>
                <div>{isAvailable(detailModel, detailProvider) ? "Available" : "Unavailable"}</div>
              </div>
              <EvidenceBadge evidence="DECLARED" />
            </div>
            {isMock(detailModel, detailProvider) && (
              <div className="text-xs text-amber-600 dark:text-amber-400">Simulated — mock provider</div>
            )}
            {!hasVerificationDate(detailModel, detailProvider) && (
              <div className="text-xs text-[var(--text-secondary)]">Unverified — no verification date</div>
            )}
          </div>
        )}
      </Dialog>
    </div>
  );
}
