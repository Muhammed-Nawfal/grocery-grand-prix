import type { Lane } from "./types";

export const money = (amount: number | null | undefined) => (amount == null ? "—" : `£${amount.toFixed(2)}`);

// Team colours: each supermarket's "livery" on the track.
const TEAM_COLOURS: Record<string, string> = { tesco: "#2f86ff", sainsburys: "#ff8a1f", asda: "#7ed321", aldi: "#19c3d6", morrisons: "#f5c400" };
export const teamColour = (storeKey: string) => TEAM_COLOURS[storeKey] ?? "#9aa4b2";

/**
 * How far along the track a car is (0 to 1). We can't know how many steps an agent will need,
 * so while racing the car creeps forward and slows down near 90%. Only a finished agent crosses the line.
 */
export function progressFor(lane: Lane, itemCount: number): number {
  if (lane.status === "done") return 1;
  if (lane.status === "waiting") return 0;
  const expectedSteps = Math.max(6, itemCount * 3.5);
  return Math.max(0.04, 0.9 * (1 - Math.exp(-lane.steps / expectedSteps)));
}

export function elapsedSeconds(lane: Lane, now: number): number | null {
  if (lane.started_at == null) return null;
  return Math.max(0, (lane.finished_at ?? now) - lane.started_at);
}

export const clock = (seconds: number) =>
  `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

/** A readable one-line description of what a lane is doing. */
export function describe(lane: Lane): string {
  switch (lane.status) {
    case "waiting":
      return "On the grid";
    case "running":
      if (lane.message === "started") return "Browser open, reading the shop's website";
      return lane.message.startsWith("step") ? `Working: ${lane.message}` : lane.message;
    case "done":
      return "Chequered flag: all prices collected";
    case "blocked":
      return `Red flag: ${lane.error ?? "blocked by bot protection"}`;
    case "failed":
      return `Retired: ${lane.error ?? "the agent failed"}`;
    case "stopped":
      return "Stopped";
  }
}
