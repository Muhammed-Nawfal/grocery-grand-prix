import { clock, describe, elapsedSeconds, progressFor, teamColour } from "../lib";
import type { Incident, Lane, LaneStatus, Phase } from "../types";
import { Incidents, incidentRadio } from "./Incidents";

/** A little side-on race car, painted in the store's colour. */
function Car({ colour }: { colour: string }) {
  return (
    <svg viewBox="0 0 64 26" width="56" height="23" aria-hidden="true">
      <path d="M3 18 L9 12 L21 10 L35 5 L47 7 L62 13 L62 19 L3 19 Z" fill={colour} />
      <path d="M36 6 L46 8 L47 12 L34 12 Z" fill="#0b0d10" opacity="0.75" />
      <rect x="2" y="9" width="8" height="2.5" rx="1" fill="#e5e7eb" />
      <rect x="56" y="12" width="7" height="2" rx="1" fill="#e5e7eb" />
      <circle cx="16" cy="20" r="5" fill="#15191e" stroke="#c9d1d9" strokeWidth="1.6" />
      <circle cx="49" cy="20" r="5" fill="#15191e" stroke="#c9d1d9" strokeWidth="1.6" />
    </svg>
  );
}

function RedFlag() {
  return (
    <svg viewBox="0 0 24 26" width="22" height="24" aria-label="Red flag" role="img">
      <rect x="1" y="1" width="2.5" height="24" fill="#d1d5db" />
      <path className="wave" d="M3.5 2 L22 5 L16 9.5 L22 14 L3.5 13 Z" fill="#e10600" />
    </svg>
  );
}

const PILLS: Record<LaneStatus, { label: string; classes: string }> = {
  waiting: { label: "On the grid", classes: "bg-pit-2 text-muted" },
  running: { label: "Racing", classes: "bg-go/15 text-go" },
  done: { label: "Finished", classes: "bg-go/20 text-go" },
  blocked: { label: "Red flag", classes: "bg-f1 text-white" },
  failed: { label: "Retired", classes: "bg-flag/15 text-flag" },
  stopped: { label: "Stopped", classes: "bg-pit-2 text-muted" },
};

const code = (lane: Lane) => lane.store_name.replace(/[^a-z]/gi, "").slice(0, 3).toUpperCase();
const problem = (lane: Lane) => lane.status === "blocked" || lane.status === "failed";

/** "Memory" line: how many items started from a remembered page and, once finished, how many steps that saved. */
function MemoryNote({ lane, itemCount }: { lane: Lane; itemCount: number }) {
  const hits = lane.memory_hits ?? 0;
  if (hits === 0) return null;
  const base = lane.baseline_steps;
  let result: string | null = null;
  if (lane.status === "done" && base != null) {
    const saved = base - lane.steps;
    result = saved > 0 ? `${base} → ${lane.steps} steps, ${saved} saved` : saved < 0 ? `${base} → ${lane.steps} steps` : `${lane.steps} steps, same as before`;
  }
  return (
    <span className="mt-1 text-[10px] font-semibold uppercase tracking-wide text-purple-300" title="Product pages remembered from the last race. Prices are always read fresh.">
      Memory {hits}/{itemCount}
      {result ? ` · ${result}` : ""}
    </span>
  );
}

function LaneCard({ lane, position, itemCount, now }: { lane: Lane; position: number; itemCount: number; now: number }) {
  const colour = teamColour(lane.store_key);
  const progress = progressFor(lane, itemCount);
  const elapsed = elapsedSeconds(lane, now);
  const pill = PILLS[lane.status];

  return (
    <li className={`relative overflow-hidden rounded-2xl border p-4 ${lane.status === "blocked" ? "border-f1/60 bg-f1/10" : lane.status === "done" ? "border-go/40 bg-go/5" : "border-edge bg-pit"}`}>
      {(lane.status === "blocked" || lane.status === "done") && (
        <span className={`absolute right-0 top-0 rounded-bl-lg px-3 py-0.5 text-[10px] font-extrabold uppercase tracking-widest ${lane.status === "blocked" ? "bg-f1 text-white" : "checkered text-black"}`}>
          {lane.status === "blocked" ? "Red flag" : <span className="rounded bg-white px-1">Finished</span>}
        </span>
      )}
      <div className="grid gap-4 md:grid-cols-[150px_1fr_130px] md:items-center">
        <div className="flex items-center gap-3">
          <span className="display flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-white text-sm text-black">P{position}</span>
          <div>
            <div className="font-bold leading-tight">{lane.store_name}</div>
            <span className={`mt-1 inline-flex items-center gap-1.5 rounded px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide ${pill.classes}`}>
              {lane.status === "running" && <span className="pulse inline-block h-1.5 w-1.5 rounded-full bg-go" />}
              {pill.label}
            </span>
          </div>
        </div>

        <div className="min-w-0">
          <p className={`mb-1.5 line-clamp-2 text-xs ${problem(lane) ? "text-red-300" : "text-muted"}`}>{describe(lane)}</p>
          <div
            className="relative h-11 overflow-hidden rounded-md border-y-4 border-dashed border-y-white/70 bg-asphalt"
            role="progressbar"
            aria-label={`${lane.store_name} progress`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(progress * 100)}
          >
            <div className="lane-line absolute inset-x-0 top-1/2 h-px" />
            <div className="checkered absolute inset-y-0 right-0 w-4" aria-hidden="true" />
            <div className="car absolute top-1/2 flex -translate-y-1/2 items-center gap-1" style={{ left: `calc((100% - 92px) * ${progress} + 4px)` }}>
              <Car colour={colour} />
              {lane.status === "blocked" && <RedFlag />}
            </div>
          </div>
          <div className="mt-1.5 flex items-center justify-between text-[11px] text-muted">
            {lane.watch_url ? (
              <a href={lane.watch_url} target="_blank" rel="noreferrer" className="font-semibold text-f1 hover:underline">
                ◉ Watch live ↗
              </a>
            ) : (
              <span>Agent {String(position).padStart(2, "0")}</span>
            )}
            <span className="num">{Math.round(progress * 100)}% complete</span>
          </div>
        </div>

        <div className="flex items-baseline gap-3 md:flex-col md:items-end md:gap-0">
          <span className="text-[10px] font-semibold uppercase tracking-widest text-muted">Race time</span>
          <span className={`num text-3xl font-extrabold ${problem(lane) ? "text-muted line-through" : ""}`}>{elapsed == null ? "–:––" : clock(elapsed)}</span>
          <span className="num text-xs text-muted">{lane.steps} {lane.steps === 1 ? "step" : "steps"}</span>
          <MemoryNote lane={lane} itemCount={itemCount} />
        </div>
      </div>
    </li>
  );
}

/** Cars sorted by how far along they are, with finished cars first. */
function orderLanes(lanes: Lane[], itemCount: number): Lane[] {
  return [...lanes].sort((a, b) => {
    const rank = (l: Lane) => (l.status === "done" ? 2 + (1 - (l.finished_at ?? 0) / 1e12) : problem(l) ? -1 : progressFor(l, itemCount));
    return rank(b) - rank(a);
  });
}

function TimingTower({ ordered, itemCount, live }: { ordered: Lane[]; itemCount: number; live: boolean }) {
  const leader = ordered[0];
  return (
    <section aria-label="Timing tower" className="rounded-2xl border border-edge bg-pit p-4">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-[10px] font-bold uppercase tracking-[0.25em] text-muted">Timing tower</h2>
        {live && <span className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-widest text-f1"><span className="pulse h-1.5 w-1.5 rounded-full bg-f1" /> Live</span>}
      </div>
      <ol className="space-y-2">
        {ordered.map((lane, i) => {
          const gap = leader ? Math.round((progressFor(leader, itemCount) - progressFor(lane, itemCount)) * 100) : 0;
          return (
            <li key={lane.store_key} className="flex items-center gap-3 rounded-lg bg-asphalt px-3 py-2">
              <span className="display w-4 text-sm">{i + 1}</span>
              <span className="h-5 w-1 rounded" style={{ background: teamColour(lane.store_key) }} aria-hidden="true" />
              <span className="font-bold tracking-wider">{code(lane)}</span>
              <span className={`num ml-auto text-xs ${problem(lane) ? "font-bold text-f1" : i === 0 ? "font-bold text-purple-300" : "text-muted"}`}>
                {problem(lane) ? "RED FLAG" : i === 0 ? "LEADER" : `−${gap}%`}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

/** Plain-English "team radio" lines built from what the agents are doing right now. */
function TeamRadio({ lanes, incidents }: { lanes: Lane[]; incidents: Incident[] }) {
  const lines = lanes
    .map((lane) => {
      const incident = incidents.find((i) => i.store_key === lane.store_key);
      if (incident) return { ...incidentRadio(incident), who: "Race engineer" };
      if (lane.status === "blocked") return { urgent: true, who: "Race engineer", text: `Box box, ${lane.store_name} blocked. ${lane.error ?? "Bot protection."}` };
      if (lane.status === "failed") return { urgent: true, who: "Race engineer", text: `${lane.store_name} retired: ${lane.error ?? "the agent failed"}.` };
      if (lane.status === "done") return { urgent: false, who: lane.store_name, text: "All prices collected. Chequered flag." };
      if (lane.status === "running" && lane.message && lane.message !== "started")
        return { urgent: false, who: lane.store_name, text: lane.message.startsWith("step") ? `Checking prices, ${lane.steps} ${lane.steps === 1 ? "step" : "steps"} in.` : lane.message };
      return null;
    })
    .filter((l): l is { urgent: boolean; who: string; text: string } => l !== null)
    .sort((a, b) => Number(b.urgent) - Number(a.urgent))
    .slice(0, 3);

  return (
    <section aria-label="Team radio" className="rounded-2xl border border-edge bg-pit p-4">
      <h2 className="mb-3 text-[10px] font-bold uppercase tracking-[0.25em] text-muted">Team radio</h2>
      {lines.length === 0 ? (
        <p className="text-xs text-muted">Radio is quiet. Agents are warming up.</p>
      ) : (
        <ul className="space-y-2" aria-live="polite">
          {lines.map((line) => (
            <li key={line.who + line.text} className={`rounded-lg border-l-2 bg-asphalt p-3 ${line.urgent ? "border-f1" : "border-edge"}`}>
              <p className={`text-[10px] font-bold uppercase tracking-widest ${line.urgent ? "text-f1" : "text-muted"}`}>{line.who}</p>
              <p className="mt-1 text-sm italic">“{line.text}”</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

interface TrackProps {
  lanes: Lane[];
  itemCount: number;
  now: number;
  phase: Phase | null;
  hasResults: boolean;
  onSkipToResults: () => void;
  incidents?: Incident[];
}

/** The "Live race" page. */
export function Track({ lanes, itemCount, now, phase, hasResults, onSkipToResults, incidents = [] }: TrackProps) {
  const ordered = orderLanes(lanes, itemCount);
  const positions = new Map(ordered.map((l, i) => [l.store_key, i + 1]));
  const starts = lanes.map((l) => l.started_at).filter((s): s is number => s != null);
  const raceClock = starts.length ? clock(Math.max(0, Math.max(...lanes.map((l) => l.finished_at ?? now)) - Math.min(...starts))) : "0:00";
  const running = phase === "running";

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-[10px] font-bold uppercase tracking-[0.25em] text-f1">— Live comparison</p>
          <h1 className="mt-1 text-3xl font-extrabold tracking-tight">{running ? "The agents are racing" : phase === "done" ? "The race is over" : "The agents are on the grid"}</h1>
        </div>
        <div className="flex items-center gap-2">
          <span className="num rounded-full border border-edge bg-pit px-4 py-1.5 text-sm font-bold">⏱ {raceClock}</span>
          <span className={`rounded-full border px-3 py-1.5 text-xs font-semibold ${running ? "border-go/40 bg-go/10 text-go" : "border-edge text-muted"}`}>
            {running ? "● Race in progress" : phase === "done" ? "Race complete" : phase === "stopped" ? "Stopped" : "Waiting"}
          </span>
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-[1fr_300px]">
        <ol aria-label="Race track" className="space-y-3">
          {ordered.map((lane) => (
            <LaneCard key={lane.store_key} lane={lane} position={positions.get(lane.store_key) ?? 1} itemCount={itemCount} now={now} />
          ))}
        </ol>
        <aside className="space-y-4">
          <TimingTower ordered={ordered} itemCount={itemCount} live={running} />
          <TeamRadio lanes={lanes} incidents={incidents} />
          <Incidents incidents={incidents} />
        </aside>
      </div>

      <div className="flex items-center justify-between rounded-2xl border border-edge bg-pit px-4 py-3 text-sm text-muted">
        <span>✦ Agents read each shop like a person would, including Clubcard and Nectar prices where visible.</span>
        {hasResults && (
          <button type="button" onClick={onSkipToResults} className="shrink-0 font-bold text-white hover:text-f1">
            {running ? "Skip to final results →" : "See results →"}
          </button>
        )}
      </div>
    </div>
  );
}
