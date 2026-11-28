import { useEffect, useMemo, useState } from "react";
import { Header, SimulationBanner } from "./components/Header";
import { RaceControl, parseItems, type RaceForm } from "./components/RaceControl";
import { Results } from "./components/Results";
import { Track } from "./components/Track";
import { useNow, useRace } from "./hooks";
import type { Lane } from "./types";

export default function App() {
  const { config, snapshot, connection, error, clockOffset, running, start, stop } = useRace();
  const now = useNow(running, clockOffset);
  const [form, setForm] = useState<RaceForm>({ itemsText: "", stores: [], rankBy: "standard" });

  // Fill the form with the server's defaults once they arrive.
  useEffect(() => {
    if (config) setForm((f) => ({ ...f, itemsText: config.default_items.join("\n"), stores: config.default_stores }));
  }, [config]);

  // Before any race, show the chosen stores waiting on the grid so the page isn't empty.
  const gridLanes: Lane[] = useMemo(
    () =>
      (config?.stores ?? [])
        .filter((store) => form.stores.includes(store.key))
        .map((store) => ({
          store_key: store.key, store_name: store.name, status: "waiting" as const, message: "",
          steps: 0, started_at: null, finished_at: null, watch_url: null, error: null,
        })),
    [config, form.stores],
  );

  const lanes = snapshot?.lanes ?? gridLanes;
  const itemCount = snapshot?.items.length ?? parseItems(form.itemsText).length;

  return (
    <div className="min-h-screen pb-12">
      {config?.simulated && <SimulationBanner />}
      <Header phase={snapshot?.phase ?? null} anyLaneRunning={lanes.some((l) => l.status === "running")} connection={connection} />

      <main className="mx-auto max-w-6xl space-y-5 px-4 py-6">
        {config ? (
          <RaceControl
            config={config}
            form={form}
            onChange={setForm}
            running={running}
            error={error}
            onStart={() => start(parseItems(form.itemsText), form.stores, form.rankBy)}
            onStop={stop}
          />
        ) : (
          <p role={error ? "alert" : "status"} className="rounded-xl border border-edge bg-pit p-4 text-sm text-muted">
            {error ?? "Connecting to the race server…"}
          </p>
        )}

        {lanes.length > 0 && <Track lanes={lanes} itemCount={itemCount} now={now} />}

        {snapshot?.phase === "error" && (
          <p role="alert" className="rounded-xl border border-f1/40 bg-f1/10 p-4 text-sm text-red-200">
            The race hit a problem on our side: {snapshot.error}
          </p>
        )}
        {snapshot?.phase === "stopped" && <p className="text-center text-sm text-muted">Race stopped. Change the list and start again.</p>}
        {snapshot?.leaderboard && <Results board={snapshot.leaderboard} />}

        <p className="pt-2 text-center text-xs text-muted">
          Agents only read prices, like a shopper would. Nothing is bought and checkout is never touched.
        </p>
      </main>
    </div>
  );
}
