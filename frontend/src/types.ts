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
  memory_hits?: number; // items that started from a remembered product page
  baseline_steps?: number | null; // steps the last race WITHOUT memory took at this store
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

export type BasketStatus = "pending" | "running" | "awaiting_approval" | "approved" | "rejected" | "failed" | "stopped";

export interface BasketLine {
  requested: string;
  product_name: string | null;
  quantity: number | null;
  price_gbp: number | null;
  in_basket: boolean;
  note: string | null;
}

export interface BasketResult {
  store: string;
  signed_in: boolean;
  lines: BasketLine[];
  items_total_gbp: number | null;
  delivery_fee_gbp: number | null;
  extra_charges_gbp: number | null;
  estimated_total_gbp: number | null;
  basket_page_url: string | null;
  notes: string | null;
}

/** The "pit stop": building the basket at the winner in the user's own Chrome, then asking for approval. */
export interface Basket {
  store_key: string;
  store_name: string;
  status: BasketStatus;
  message: string;
  steps: number;
  watch_url: string | null;
  summary: string | null; // the basket as the agent read it, shown while waiting for approval
  approval_deadline: number | null; // unix seconds: auto-rejects at this time
  started_at: number;
  finished_at: number | null;
  error: string | null;
  needs_login: boolean; // failed because the store wanted a sign-in
  login_url: string | null; // the store's site, where its Sign in link is
  basket_url: string | null; // the store's basket page, once built
  missing: string[]; // requested items the agent did not see in the basket
  result: BasketResult | null;
  simulated: boolean;
}

export type IncidentStatus = "firing" | "resolved" | "resolved_via_fallback" | "needs_human";

/** A red flag worked through on screen (backend/incidents.py). */
export interface Incident {
  id: string;
  race_id: string;
  store_key: string;
  store: string;
  kind: "blocked" | "failed";
  problem: string;
  session_url: string | null;
  exit_ip: string | null;
  exit_org: string | null;
  steps: number;
  retries: number;
  reference_id: string | null;
  status: IncidentStatus;
  created_at: number; // unix seconds
  resolved_at: number | null;
  timeline: { at: number; text: string }[];
  alert: string | null; // the real result of the latest incident.io POST, e.g. "Sent to incident.io (202)"
  alert_state: "none" | "sending" | "sent" | "error" | "not_connected" | "simulated";
  alert_payload: Record<string, unknown>; // the incident in incident.io alert-event format
}

export interface RaceSnapshot {
  id: string;
  phase: Phase;
  error: string | null;
  items: string[];
  rank_by: RankBy;
  lanes: Lane[];
  leaderboard: Leaderboard | null;
  basket: Basket | null;
  incidents?: Incident[];
  steps_total?: number; // steps taken by all agents so far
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
  basket_simulated: boolean;
  approval_timeout_s: number;
  postcode_supported: boolean; // the backend can read delivery charges for a postcode
}
