import { api } from "./api";

export interface SymbolHit { symbol: string; name: string; type: string }
const cache = new Map<string, SymbolHit[]>(); // per-session: repeat queries cost no Finnhub calls

/** US-listed securities matching a ticker or name (backend: Finnhub symbol search). */
export async function searchSymbols(q: string): Promise<SymbolHit[]> {
  const key = q.trim().toLowerCase();
  if (!key) return [];
  const hit = cache.get(key);
  if (hit) return hit;
  const { results } = await api.get<{ results: SymbolHit[] }>(`/news/symbols?q=${encodeURIComponent(q.trim())}`);
  cache.set(key, results);
  return results;
}
