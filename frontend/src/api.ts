import type { Config, RaceSnapshot, RankBy } from "./types";

// All calls go to /api/..., which Vite forwards to the FastAPI backend (see vite.config.ts).

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) throw new Error(await errorMessage(response));
  return response.json() as Promise<T>;
}

// FastAPI errors look like {"detail": "text"} or {"detail": [{"msg": "..."}]}. Turn either into one readable line.
async function errorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return body.detail.map((d: { msg: string }) => d.msg.replace(/^Value error, /, "")).join("; ");
  } catch {
    // not JSON: fall through to the status text
  }
  return `${response.status} ${response.statusText}`.trim();
}

export const getConfig = () => request<Config>("/api/config");

export const startRace = (body: { items: string[]; stores: string[]; rank_by: RankBy; postcode?: string }) =>
  request<{ id: string }>("/api/races", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });

export const stopRace = (id: string) => request<{ id: string; phase: string }>(`/api/races/${id}/stop`, { method: "POST" });

// The most recent race, if the server has one (lets a refreshed page pick up where it left off).
export async function getLatestRace(): Promise<RaceSnapshot | null> {
  const response = await fetch("/api/races/latest");
  return response.ok ? ((await response.json()) as RaceSnapshot) : null;
}

// Phase 1 (the pit stop): build the basket at the winner, then send the user's decision.
export const startBasket = (raceId: string) =>
  request<{ id: string; store_key: string }>(`/api/races/${raceId}/basket`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({}),
  });

export const decideBasket = (raceId: string, approve: boolean) =>
  request<{ ok: boolean }>(`/api/races/${raceId}/basket/decision`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ approve }),
  });

export const stopBasket = (raceId: string) => request<{ status: string | null }>(`/api/races/${raceId}/basket/stop`, { method: "POST" });
