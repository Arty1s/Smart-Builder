import { api } from "./api";
import type { Model } from "./types";

let cache: Model[] | null = null;
let inflight: Promise<Model[]> | null = null;

export async function getModels(force = false): Promise<Model[]> {
  if (!force && cache) return cache;
  if (!force && inflight) return inflight;
  inflight = (async () => {
    try {
      const ms = await api.get<Model[]>("/models");
      const list = Array.isArray(ms) ? ms : [];
      cache = list;
      return list;
    } finally {
      inflight = null;
    }
  })();
  return inflight;
}

export function clearModelCache() {
  cache = null;
  inflight = null;
}