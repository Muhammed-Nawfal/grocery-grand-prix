import type { Connection } from "../hooks";
import type { Phase } from "../types";

export type Page = "grid" | "race" | "results" | "login" | "register";
export interface User {
  name: string;
  email: string;
}

/** Five lights: red while we wait for the agents, green once they are racing, dark when idle. */
export function StartLights({ mode }: { mode: "off" | "red" | "green" }) {
  return (
    <div className="flex gap-2 rounded-xl border border-edge bg-black/60 px-3 py-2" aria-hidden="true">
      {[0, 1, 2, 3, 4].map((i) => (
        <span key={i} className={`light ${mode === "off" ? "" : mode}`} />
      ))}
    </div>
  );
}

export function FlagLogo({ size = 40 }: { size?: number }) {
  return (
    <div className="flex shrink-0 items-center justify-center rounded-xl bg-f1 shadow-lg shadow-f1/30" style={{ width: size, height: size }} aria-hidden="true">
      <svg viewBox="0 0 24 24" width={size * 0.5} height={size * 0.5} fill="none" stroke="white" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M5 21V4" />
        <path d="M5 4h13l-3 4.5 3 4.5H5" />
      </svg>
    </div>
  );
}

interface HeaderProps {
  page: Page;
  onNavigate: (page: Page) => void;
  user: User | null;
  onLogout: () => void;
  canSeeRace: boolean;
  canSeeResults: boolean;
  phase: Phase | null;
  connection: Connection;
}

export function Header({ page, onNavigate, user, onLogout, canSeeRace, canSeeResults, connection }: HeaderProps) {
  const tabs: { id: Page; label: string; enabled: boolean }[] = [
    { id: "grid", label: "01 Grid", enabled: true },
    { id: "race", label: "02 Live race", enabled: canSeeRace },
    { id: "results", label: "03 Results", enabled: canSeeResults },
  ];
  return (
    <header className="border-b border-edge bg-black/40 backdrop-blur">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3">
        <button type="button" onClick={() => onNavigate("grid")} className="flex items-center gap-3 text-left">
          <FlagLogo />
          <span>
            <span className="block text-lg font-extrabold leading-none tracking-tight">Grocery Grand Prix</span>
            <span className="mt-1 block text-[10px] font-semibold uppercase tracking-[0.25em] text-muted">Smart basket racing</span>
          </span>
        </button>

        <nav aria-label="Pages" className="order-last flex w-full justify-center sm:order-none sm:w-auto">
          <div className="inline-flex gap-1 rounded-full border border-edge bg-pit p-1">
            {tabs.map((tab) => {
              const active = page === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  disabled={!tab.enabled}
                  aria-current={active ? "page" : undefined}
                  onClick={() => onNavigate(tab.id)}
                  className={`rounded-full px-4 py-1.5 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-40 ${
                    active ? "bg-white text-black" : "text-muted hover:text-white"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>
        </nav>

        <div className="flex items-center gap-3">
          {connection === "reconnecting" && (
            <span role="status" className="rounded-md bg-flag/15 px-2 py-1 text-xs font-semibold text-flag">
              Reconnecting…
            </span>
          )}
          {user ? (
            <>
              <span className="hidden text-sm text-muted sm:inline">{user.name}</span>
              <button type="button" onClick={onLogout} className="display rounded-md border border-edge px-3 py-1.5 text-xs hover:border-f1">
                Log out
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={() => onNavigate("login")}
              className="display rounded-md border border-edge bg-pit px-4 py-1.5 text-xs hover:border-f1"
            >
              Log in
            </button>
          )}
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
