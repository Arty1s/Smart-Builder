"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Plug, Send, Globe, Boxes, Trash2, RefreshCw, Wrench } from "lucide-react";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";
import Select from "@/components/ui/Select";
import Badge from "@/components/ui/Badge";
import Dialog from "@/components/ui/Dialog";
import EmptyState from "@/components/ui/EmptyState";
import {
  integrationsApi,
  statusLabel,
  type CatalogItem,
  type Connection,
  type IntegrationField,
  type IntegrationTool,
} from "@/lib/integrations";

const ICONS: Record<string, React.ReactNode> = {
  telegram: <Send size={16} />,
  custom_api: <Globe size={16} />,
  mcp: <Boxes size={16} />,
};

function errText(e: unknown): string {
  const anyE = e as { body?: string; message?: string };
  if (anyE?.body) {
    try {
      const parsed = JSON.parse(anyE.body);
      if (typeof parsed?.detail === "string") return parsed.detail;
    } catch {
      /* not JSON */
    }
  }
  return anyE?.message || "Something went wrong";
}

function initialValues(fields: IntegrationField[]): Record<string, string | boolean> {
  const out: Record<string, string | boolean> = {};
  for (const f of fields) {
    if (f.type === "checkbox") out[f.name] = Boolean(f.default);
    else if (f.default !== undefined) out[f.name] = String(f.default);
    else out[f.name] = "";
  }
  return out;
}

function FieldInput({
  field,
  value,
  onChange,
  editing,
}: {
  field: IntegrationField;
  value: string | boolean;
  onChange: (v: string | boolean) => void;
  editing: boolean;
}) {
  const id = `int-field-${field.name}`;
  const label = (
    <label htmlFor={id} className="text-sm font-medium">
      {field.label}
      {field.required && !editing ? <span className="text-[var(--muted)]"> *</span> : null}
    </label>
  );
  const help = field.help ? <p className="text-xs text-[var(--muted)] mt-1">{field.help}</p> : null;
  if (field.type === "checkbox") {
    return (
      <div>
        <label className="inline-flex items-center gap-2 text-sm">
          <input id={id} type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} />
          {field.label}
        </label>
        {help}
      </div>
    );
  }
  if (field.type === "select") {
    return (
      <div className="space-y-1">
        {label}
        <Select
          id={id}
          className="w-full"
          value={String(value)}
          onChange={(e) => onChange(e.target.value)}
          options={field.options || []}
        />
        {help}
      </div>
    );
  }
  if (field.type === "textarea") {
    return (
      <div className="space-y-1">
        {label}
        <textarea
          id={id}
          rows={4}
          value={String(value)}
          onChange={(e) => onChange(e.target.value)}
          className="w-full bg-[var(--panel)] border border-[var(--border)] rounded-[10px] px-3 py-2 text-xs font-mono text-[var(--text)] focus:outline-none focus:border-[var(--accent)]"
        />
        {help}
      </div>
    );
  }
  return (
    <div className="space-y-1">
      {label}
      <Input
        id={id}
        type={field.type === "password" ? "password" : "text"}
        autoComplete="off"
        placeholder={field.secret && editing ? "Leave blank to keep the saved value" : undefined}
        value={String(value)}
        onChange={(e) => onChange(e.target.value)}
      />
      {help}
    </div>
  );
}

function visibleFields(item: CatalogItem, values: Record<string, string | boolean>): IntegrationField[] {
  const auth = String(values.auth_type || "");
  return item.fields.filter((f) => {
    if (f.name === "auth_name") return auth === "header" || auth === "query";
    if (f.name === "token") return auth !== "none" && auth !== "basic";
    if (f.name === "username" || f.name === "password") return auth === "basic";
    return true;
  });
}

function ConnectDialog({
  item,
  existing,
  onClose,
  onSaved,
}: {
  item: CatalogItem | null;
  existing: Connection | null;
  onClose: () => void;
  onSaved: (c: Connection) => void;
}) {
  const [values, setValues] = useState<Record<string, string | boolean>>({});
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!item) return;
    const base = initialValues(item.fields);
    if (existing) {
      for (const f of item.fields) {
        if (!f.secret && existing.config[f.name] !== undefined && typeof existing.config[f.name] !== "object") {
          base[f.name] = existing.config[f.name];
        }
      }
    }
    setValues(base);
    setName(existing?.name || "");
    setError(null);
  }, [item, existing]);

  if (!item) return null;
  const fields = visibleFields(item, values);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const data: Record<string, unknown> = {};
    for (const f of fields) {
      const v = values[f.name];
      if (f.secret && existing && v === "") continue;
      if (f.type !== "checkbox" && v === "" && !f.required) continue;
      data[f.name] = v;
    }
    try {
      const saved = existing
        ? await integrationsApi.update(existing.id, name || undefined, data)
        : await integrationsApi.create(item.kind, name || undefined, data);
      onSaved(saved);
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open={!!item}
      onClose={onClose}
      title={existing ? `Edit ${existing.name}` : `Connect ${item.label}`}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="secondary" size="sm" onClick={onClose} type="button">Cancel</Button>
          <Button size="sm" type="submit" form="integration-form" disabled={busy}>
            {busy ? "Connecting…" : existing ? "Save" : "Connect"}
          </Button>
        </div>
      }
    >
      <form id="integration-form" onSubmit={submit} className="space-y-4">
        <p className="text-xs text-[var(--muted)]">{item.description}</p>
        <div className="space-y-1">
          <label htmlFor="int-name" className="text-sm font-medium">Name</label>
          <Input id="int-name" placeholder={item.label} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        {fields.map((f) => (
          <FieldInput
            key={f.name}
            field={f}
            editing={!!existing}
            value={values[f.name] ?? ""}
            onChange={(v) => setValues((prev) => ({ ...prev, [f.name]: v }))}
          />
        ))}
        <p className="text-xs text-[var(--muted)]">Keys and tokens are encrypted and never shown again.</p>
        {error && <div role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</div>}
      </form>
    </Dialog>
  );
}

function ToolsDialog({ conn, onClose }: { conn: Connection | null; onClose: () => void }) {
  const [tools, setTools] = useState<IntegrationTool[]>([]);
  const [selected, setSelected] = useState<string>("");
  const [args, setArgs] = useState("{}");
  const [output, setOutput] = useState<string>("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!conn) return;
    setOutput("");
    setArgs("{}");
    integrationsApi
      .tools(conn.id)
      .then((r) => {
        setTools(r.tools);
        setSelected(r.tools[0]?.name || "");
      })
      .catch((e) => setOutput(errText(e)));
  }, [conn]);

  if (!conn) return null;
  const tool = tools.find((t) => t.name === selected);

  const run = async () => {
    setBusy(true);
    setOutput("");
    try {
      const parsed = args.trim() ? JSON.parse(args) : {};
      const r = await integrationsApi.callTool(conn.id, selected, parsed);
      setOutput(JSON.stringify(r.result, null, 2));
    } catch (e) {
      setOutput(e instanceof SyntaxError ? "Arguments must be valid JSON" : errText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={!!conn} onClose={onClose} title={`${conn.name} tools`}>
      {tools.length === 0 ? (
        <p className="text-sm text-[var(--muted)]">No tools yet.</p>
      ) : (
        <div className="space-y-3">
          <Select
            aria-label="Tool"
            className="w-full"
            value={selected}
            onChange={(e) => setSelected(e.target.value)}
            options={tools.map((t) => ({ value: t.name, label: t.name + (t.side_effects ? " (makes changes)" : "") }))}
          />
          {tool && <p className="text-xs text-[var(--muted)]">{tool.description}</p>}
          {tool && Object.keys(tool.parameters?.properties || {}).length > 0 && (
            <p className="text-xs text-[var(--muted)]">
              Arguments: {Object.keys(tool.parameters.properties).join(", ")}
            </p>
          )}
          <textarea
            aria-label="Arguments (JSON)"
            rows={4}
            value={args}
            onChange={(e) => setArgs(e.target.value)}
            className="w-full bg-[var(--panel)] border border-[var(--border)] rounded-[10px] px-3 py-2 text-xs font-mono"
          />
          <Button size="sm" onClick={run} disabled={busy || !selected}>
            {busy ? "Running…" : "Try it"}
          </Button>
          {output && (
            <pre className="text-xs bg-[var(--panel-2)] border border-[var(--border)] rounded-[10px] p-3 max-h-72 overflow-auto whitespace-pre-wrap">
              {output}
            </pre>
          )}
        </div>
      )}
    </Dialog>
  );
}

function ConnectionDetails({ conn }: { conn: Connection }) {
  const c = conn.config || {};
  if (conn.kind === "telegram") {
    const chats: { id: string; title: string }[] = c.allowed_chats || [];
    return (
      <div className="text-xs text-[var(--muted)] space-y-1">
        {c.bot_link && (
          <div>
            Bot:{" "}
            <a className="underline" href={c.bot_link} target="_blank" rel="noreferrer">
              @{c.bot_username}
            </a>
          </div>
        )}
        {c.link_code && (
          <div>
            To link a chat, send <code className="font-mono text-[var(--text)]">/link {c.link_code}</code> to the bot.
          </div>
        )}
        <div>Linked chats: {chats.length ? chats.map((x) => x.title).join(", ") : "none yet"}</div>
      </div>
    );
  }
  if (conn.kind === "mcp") {
    return (
      <div className="text-xs text-[var(--muted)]">
        {c.server_info?.name ? `${c.server_info.name} · ` : ""}
        {conn.tool_count ?? 0} tools · {c.url}
      </div>
    );
  }
  if (conn.kind === "custom_api") {
    return (
      <div className="text-xs text-[var(--muted)]">
        {c.base_url} · {c.allow_writes ? "read & write" : "read-only"}
        {c.endpoints ? ` · ${c.endpoints} endpoints` : ""}
      </div>
    );
  }
  return null;
}

export default function IntegrationsPanel() {
  const [catalog, setCatalog] = useState<CatalogItem[]>([]);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [dialogItem, setDialogItem] = useState<CatalogItem | null>(null);
  const [editing, setEditing] = useState<Connection | null>(null);
  const [toolsFor, setToolsFor] = useState<Connection | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      const [cat, list] = await Promise.all([integrationsApi.catalog(), integrationsApi.list()]);
      setCatalog(cat.integrations);
      setConnections(list);
      setError(null);
    } catch (e) {
      setError(errText(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const byKind = useMemo(() => Object.fromEntries(catalog.map((c) => [c.kind, c])), [catalog]);
  const available = catalog.filter((c) => c.available);
  const planned = catalog.filter((c) => !c.available);

  const upsert = (c: Connection) =>
    setConnections((prev) => (prev.some((p) => p.id === c.id) ? prev.map((p) => (p.id === c.id ? c : p)) : [...prev, c]));

  const act = async (conn: Connection, action: "test" | "reconnect" | "delete") => {
    setBusyId(conn.id);
    setNotice(null);
    try {
      if (action === "delete") {
        await integrationsApi.remove(conn.id);
        setConnections((prev) => prev.filter((p) => p.id !== conn.id));
        setNotice(`${conn.name} disconnected.`);
      } else if (action === "reconnect") {
        upsert(await integrationsApi.reconnect(conn.id));
        setNotice(`${conn.name} refreshed.`);
      } else {
        const r = await integrationsApi.test(conn.id);
        upsert(r.integration);
        setNotice(r.result.ok ? `${conn.name}: connection works.` : `${conn.name}: ${r.result.error || "test failed"}`);
      }
    } catch (e) {
      setNotice(errText(e));
    } finally {
      setBusyId(null);
    }
  };

  if (loading) return <Card><p className="text-sm text-[var(--muted)]">Loading integrations…</p></Card>;

  return (
    <div className="space-y-4">
      {error && <div role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</div>}
      {notice && <p role="status" className="text-sm text-[var(--muted)]">{notice}</p>}

      <Card>
        <h2 className="font-semibold mb-1">Your connections</h2>
        <p className="text-xs text-[var(--muted)] mb-3">Services Smart-Builder can use on your behalf.</p>
        {connections.length === 0 ? (
          <EmptyState title="Nothing connected yet" description="Pick a service below to connect it." />
        ) : (
          <ul className="divide-y divide-[var(--border)]">
            {connections.map((conn) => {
              const s = statusLabel(conn.status);
              return (
                <li key={conn.id} className="py-3 flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2 text-sm font-medium">
                      {ICONS[conn.kind] || <Plug size={16} />}
                      <span className="truncate">{conn.name}</span>
                      <Badge variant={s.variant}>{s.text}</Badge>
                    </div>
                    <ConnectionDetails conn={conn} />
                    {conn.status_detail && <p className="text-xs text-[var(--muted)]">{conn.status_detail}</p>}
                  </div>
                  <div className="flex flex-wrap gap-1.5 shrink-0">
                    <Button size="sm" variant="secondary" onClick={() => setToolsFor(conn)} disabled={busyId === conn.id}>
                      <Wrench size={13} /> Tools
                    </Button>
                    <Button size="sm" variant="secondary" onClick={() => act(conn, "test")} disabled={busyId === conn.id}>
                      Test
                    </Button>
                    <Button size="sm" variant="ghost" aria-label="Refresh" onClick={() => act(conn, "reconnect")} disabled={busyId === conn.id}>
                      <RefreshCw size={13} />
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        setEditing(conn);
                        setDialogItem(byKind[conn.kind] || null);
                      }}
                    >
                      Edit
                    </Button>
                    <Button size="sm" variant="ghost" aria-label="Disconnect" onClick={() => act(conn, "delete")} disabled={busyId === conn.id}>
                      <Trash2 size={13} />
                    </Button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </Card>

      <Card>
        <h2 className="font-semibold mb-3">Add a connection</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          {available.map((item) => (
            <div key={item.kind} className="border border-[var(--border)] rounded-[12px] p-3 flex flex-col gap-2">
              <div className="flex items-center gap-2 text-sm font-medium">
                {ICONS[item.kind] || <Plug size={16} />} {item.label}
                <span className="text-xs text-[var(--muted)] font-normal">{item.category}</span>
              </div>
              <p className="text-xs text-[var(--muted)] flex-1">{item.description}</p>
              <div>
                <Button
                  size="sm"
                  onClick={() => {
                    setEditing(null);
                    setDialogItem(item);
                  }}
                >
                  Connect
                </Button>
              </div>
            </div>
          ))}
        </div>
      </Card>

      {planned.length > 0 && (
        <Card>
          <h2 className="font-semibold mb-3">Coming soon</h2>
          <ul className="space-y-2">
            {planned.map((item) => (
              <li key={item.kind} className="text-sm flex flex-col sm:flex-row sm:items-center sm:justify-between gap-1">
                <span>
                  <span className="font-medium">{item.label}</span>{" "}
                  <span className="text-xs text-[var(--muted)]">{item.description}</span>
                </span>
                <Badge variant="muted">Coming soon</Badge>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <ConnectDialog
        item={dialogItem}
        existing={editing}
        onClose={() => {
          setDialogItem(null);
          setEditing(null);
        }}
        onSaved={(c) => {
          upsert(c);
          setDialogItem(null);
          setEditing(null);
          setNotice(c.status === "active" ? `${c.name} connected.` : `${c.name} saved: ${statusLabel(c.status).text}.`);
        }}
      />
      <ToolsDialog conn={toolsFor} onClose={() => setToolsFor(null)} />
    </div>
  );
}
