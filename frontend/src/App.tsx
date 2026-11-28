import { useEffect, useMemo, useRef, useState } from "react";
import { Auth } from "./components/Auth";
import { Header, SimulationBanner, type Page, type User } from "./components/Header";
import { RaceControl, parseItems, type RaceForm } from "./components/RaceControl";
import { PitStop } from "./components/PitStop";
import { Results } from "./components/Results";
import { Track } from "./components/Track";
import { useNow, useRace } from "./hooks";
import type { Lane } from "./types";

const USER_KEY = "ggp.user";
const loadUser = (): User | null => {
  try {
    return JSON.parse(localStorage.getItem(USER_KEY) ?? "null");
  } catch {
    return null;
  }
};

export default function App() {
  const { config, snapshot, connection, error, clockOffset, running, basketActive, start, stop, buildBasket, decide, stopBuilding } = useRace();
  const now = useNow(running || basketActive, clockOffset);
  const [form, setForm] = useState<RaceForm>({ itemsText: "", stores: [], rankBy: "standard", postcode: "" });
  const [page, setPage] = useState<Page>("grid");
  const [user, setUser] = useState<User | null>(loadUser);

  // Fill the form with the server's defaults once they arrive.
  useEffect(() => {
    if (config) setForm((f) => ({ ...f, itemsText: config.default_items.join("\n"), stores: config.default_stores }));
  }, [config]);

  // Move through the tabs by themselves: a new race opens "Live race", a finished one opens "Results".
  const raceId = snapshot?.id;
  const hasBoard = Boolean(snapshot?.leaderboard);
  const lastRace = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (raceId && raceId !== lastRace.current) {
      lastRace.current = raceId;
      setPage((p) => (p === "login" || p === "register" ? p : hasBoard ? "results" : "race"));
    }
  }, [raceId, hasBoard]);
  const prevBoard = useRef(false);
  useEffect(() => {
    if (hasBoard && !prevBoard.current) setPage((p) => (p === "race" ? "results" : p));
    prevBoard.current = hasBoard;
  }, [hasBoard]);

  const login = (u: User) => {
    setUser(u);
    try {
      localStorage.setItem(USER_KEY, JSON.stringify(u));
    } catch {
      /* storage blocked: stay signed in for this tab only */
    }
    setPage("grid");
  };
  const logout = () => {
    setUser(null);
    try {
      localStorage.removeItem(USER_KEY);
    } catch {
      /* ignore */
    }
  };

  // Before any race, show the chosen stores waiting on the grid.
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
  const board = snapshot?.leaderboard ?? null;
  const starts = lanes.map((l) => l.started_at).filter((s): s is number => s != null);
  const ends = lanes.map((l) => l.finished_at).filter((s): s is number => s != null);
  const raceSeconds = starts.length && ends.length ? Math.max(...ends) - Math.min(...starts) : null;

  return (
    <div className="min-h-screen pb-12">
      {config?.simulated && <SimulationBanner />}
      <Header
        page={page}
        onNavigate={setPage}
        user={user}
        onLogout={logout}
        canSeeRace={Boolean(snapshot)}
        canSeeResults={hasBoard}
        phase={snapshot?.phase ?? null}
        connection={connection}
      />

      <main className="mx-auto max-w-6xl space-y-5 px-4 py-6">
        {(page === "login" || page === "register") && <Auth mode={page} onSwitch={setPage} onDone={login} />}

        {page === "grid" &&
          (config ? (
            <RaceControl
              config={config}
              form={form}
              onChange={setForm}
              running={running}
              error={error}
              onStart={() => start(parseItems(form.itemsText), form.stores, form.rankBy, form.postcode)}
              onStop={stop}
            />
          ) : (
            <p role={error ? "alert" : "status"} className="rounded-xl border border-edge bg-pit p-4 text-sm text-muted">
              {error ?? "Connecting to the race server…"}
            </p>
          ))}

        {page === "race" && (
          <>
            <Track lanes={lanes} itemCount={itemCount} now={now} phase={snapshot?.phase ?? null} hasResults={hasBoard} onSkipToResults={() => setPage("results")} incidents={snapshot?.incidents ?? []} />
            {snapshot?.phase === "error" && (
              <p role="alert" className="rounded-xl border border-f1/40 bg-f1/10 p-4 text-sm text-red-200">
                The race hit a problem on our side: {snapshot.error}
              </p>
            )}
            {snapshot?.phase === "stopped" && <p className="text-center text-sm text-muted">Race stopped. Go back to the grid to change the list and start again.</p>}
          </>
        )}

        {page === "results" && board && (
          <div className="grid gap-5 lg:grid-cols-[1fr_340px]">
            <Results board={board} raceSeconds={raceSeconds} />
            {board.winner_key ? (
              <aside className="lg:sticky lg:top-4 lg:self-start">
                <PitStop
                  board={board}
                  basket={snapshot?.basket ?? null}
                  now={now}
                  simulated={snapshot?.basket?.simulated ?? config?.basket_simulated ?? false}
                  error={error}
                  onBuild={buildBasket}
                  onDecide={decide}
                  onStop={stopBuilding}
                />
              </aside>
            ) : (
              <p className="rounded-xl border border-edge bg-pit p-4 text-sm text-muted">No store finished, so there is no winning basket to build.</p>
            )}
          </div>
        )}

        {page !== "login" && page !== "register" && (
          <p className="pt-2 text-center text-xs text-muted">
            Agents only read prices, like a shopper would. The basket is built in your own browser and checkout is never touched: you pay.
          </p>
        )}
      </main>
    </div>
  );
}
