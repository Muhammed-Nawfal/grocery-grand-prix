// These types mirror what the FastAPI backend sends (backend/main.py and backend/compare.py).
// If you change a field there, change it here too.

export type LaneStatus = "waiting" | "running" | "done" | "blocked" | "failed" | "stopped";
export type Phase = "running" | "done" | "stopped" | "error";
export type RankBy = "standard" | "loyalty";

export interface Lane {
  store_key: string;
  store_name: string;
  status: LaneStatus;
  message: string; // latest event, e.g. "step 7"
  steps: number;
  started_at: number | null; // unix seconds
  finished_at: number | null;
  watch_url: string | null; // live view of this store's browser
  error: string | null;
}

export interface ItemLine {
  requested: string;
  product_name: string | null;
  size: string | null;
  product_url: string | null;
  available: boolean;
  price_gbp: number | null;
  loyalty_price_gbp: number | null;
  adjusted_price_gbp: number | null;
  adjusted_loyalty_price_gbp: number | null;
  unit_price_gbp: number | null;
  unit_kind: string | null;
  is_cheapest: boolean;
  flags: string[];
}

export interface StoreEntry {
  store_key: string;
  store_name: string;
  loyalty_scheme: string | null;
  run_status: string; // done | blocked | failed
  rank: number | null; // null = not ranked
  items: ItemLine[];
  items_found: number;
  items_requested: number;
  complete: boolean;
  shelf_total_gbp: number | null;
  items_total_gbp: number | null;
  delivery_fee_gbp: number | null;
  minimum_spend_gbp: number | null;
  total_gbp: number | null;
  loyalty_total_gbp: number | null;
  has_loyalty_prices: boolean;
  flags: string[];
  watch_url: string | null;
  seconds: number;
}

export interface Leaderboard {
  items_requested: string[];
  rank_by: RankBy;
  entries: StoreEntry[]; // ranked stores first (best first), then unranked ones
  winner_key: string | null;
  winner_margin_gbp: number | null;
  headline: string;
}

export interface RaceSnapshot {
  id: string;
  phase: Phase;
  error: string | null;
  items: string[];
  rank_by: RankBy;
  lanes: Lane[];
  leaderboard: Leaderboard | null;
  server_time: number; // unix seconds on the server, used to correct for clock differences
}

export interface StoreInfo {
  key: string;
  name: string;
  loyalty_scheme: string;
}

export interface Config {
  stores: StoreInfo[];
  default_stores: string[];
  default_items: string[];
  max_items: number;
  simulated: boolean;
}
