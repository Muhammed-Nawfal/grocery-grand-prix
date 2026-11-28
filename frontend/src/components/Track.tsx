import { clock, describe, elapsedSeconds, progressFor, teamColour } from "../lib";
import type { Lane, LaneStatus } from "../types";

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
  blocked: { label: "Red flag", classes: "bg-f1/20 text-red-300" },
  failed: { label: "Retired", classes: "bg-flag/15 text-flag" },
  stopped: { label: "Stopped", classes: "bg-pit-2 text-muted" },
};

function StatusPill({ status }: { status: LaneStatus }) {
  const pill = PILLS[status];
  return (
    <span className={`mt-1 inline-flex items-center gap-1.5 rounded px-2 py-0.5 text-xs font-bold uppercase tracking-wide ${pill.classes}`}>
      {status === "running" && <span className="pulse inline-block h-1.5 w-1.5 rounded-full bg-go" />}
      {pill.label}
    </span>
  );
}

function LaneRow({ lane, itemCount, now }: { lane: Lane; itemCount: number; now: number }) {
  const colour = teamColour(lane.store_key);
  const progress = progressFor(lane, itemCount);
  const elapsed = elapsedSeconds(lane, now);
  const problem = lane.status === "blocked" || lane.status === "failed";

  return (
    <li className={`grid gap-3 p-3 sm:p-4 md:grid-cols-[170px_1fr_150px] md:items-center ${lane.status === "blocked" ? "bg-f1/10" : ""}`}>
      <div className="flex items-center gap-3">
        <span className="h-10 w-1.5 shrink-0 rounded" style={{ background: colour }} aria-hidden="true" />
        <div>
          <div className="display text-xl leading-none">{lane.store_name}</div>
          <StatusPill status={lane.status} />
        </div>
      </div>

      <div className="min-w-0">
        <div
          className="relative h-12 overflow-hidden rounded-md border border-edge bg-asphalt"
          role="progressbar"
          aria-label={`${lane.store_name} progress`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(progress * 100)}
        >
          <div className="lane-line absolute inset-x-0 top-1/2 h-px" />
          <div className="checkered absolute inset-y-0 right-0 w-5" aria-hidden="true" />
          <div className="car absolute top-1/2 flex -translate-y-1/2 items-center gap-1" style={{ left: `calc((100% - 92px) * ${progress} + 4px)` }}>
            <Car colour={colour} />
            {lane.status === "blocked" && <RedFlag />}
          </div>
        </div>
        <p className={`mt-1.5 line-clamp-2 text-xs ${problem ? "text-red-300" : "text-muted"}`}>{describe(lane)}</p>
      </div>

      <div className="flex items-center gap-4 text-sm md:flex-col md:items-start md:gap-1">
        <span className="num text-xl font-bold">{elapsed == null ? "–:––" : clock(elapsed)}</span>
        <span className="num text-xs text-muted">{lane.steps} {lane.steps === 1 ? "step" : "steps"}</span>
        {lane.watch_url && (
          <a href={lane.watch_url} target="_blank" rel="noreferrer" className="text-xs font-semibold text-f1 hover:underline">
            Watch live ↗
          </a>
        )}
      </div>
    </li>
  );
}

interface TrackProps {
  lanes: Lane[];
  itemCount: number;
  now: number;
}

export function Track({ lanes, itemCount, now }: TrackProps) {
  return (
    <section aria-label="Race track" className="overflow-hidden rounded-2xl border border-edge bg-pit">
      <div className="flex items-center justify-between border-b border-edge px-4 py-2">
        <h2 className="display text-sm tracking-widest text-muted">Track</h2>
        <span className="text-xs text-muted">Each agent browses the shop like a person would</span>
      </div>
      <ol className="divide-y divide-edge">
        {lanes.map((lane) => (
          <LaneRow key={lane.store_key} lane={lane} itemCount={itemCount} now={now} />
        ))}
      </ol>
    </section>
  );
}
