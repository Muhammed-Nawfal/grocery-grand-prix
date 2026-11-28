import type { Connection } from "../hooks";
import type { Phase } from "../types";

/** Five lights over the track: red while we wait for the agents, green once they are racing, dark when the race is over. */
function StartLights({ mode }: { mode: "off" | "red" | "green" }) {
  return (
    <div className="flex gap-2 rounded-xl border border-edge bg-black/60 px-3 py-2" aria-hidden="true">
      {[0, 1, 2, 3, 4].map((i) => (
        <span key={i} className={`light ${mode === "off" ? "" : mode}`} />
      ))}
    </div>
  );
}

interface HeaderProps {
  phase: Phase | null;
  anyLaneRunning: boolean;
  connection: Connection;
}

export function Header({ phase, anyLaneRunning, connection }: HeaderProps) {
  const lights = phase === "running" ? (anyLaneRunning ? "green" : "red") : "off";
  return (
    <header className="border-b border-edge bg-black/40">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-4">
        <div className="flex items-center gap-4">
          <div className="checkered h-12 w-3 rounded-sm" aria-hidden="true" />
          <div>
            <h1 className="display text-2xl leading-none sm:text-3xl">
              Grocery <span className="text-f1">Grand Prix</span>
            </h1>
            <p className="mt-1 text-sm text-muted">Paste a shopping list. AI agents race the supermarkets to the cheapest basket.</p>
          </div>
        </div>
        <div className="flex items-center gap-4">
          {connection === "reconnecting" && (
            <span role="status" className="rounded-md bg-flag/15 px-2 py-1 text-xs font-semibold text-flag">
              Reconnecting…
            </span>
          )}
          <StartLights mode={lights} />
        </div>
      </div>
    </header>
  );
}

/** Shown whenever the server runs with SIMULATE=1, so a fake race can never pass for a live one. */
export function SimulationBanner() {
  return (
    <div role="status" className="bg-flag px-4 py-1.5 text-center text-sm font-bold text-black">
      SIMULATED RACE: scripted stand-in agents, not live supermarket data
    </div>
  );
}
