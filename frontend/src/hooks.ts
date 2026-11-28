import { useCallback, useEffect, useRef, useState } from "react";
import { decideBasket, getConfig, getLatestRace, startBasket, startRace, stopBasket, stopRace } from "./api";
import type { Config, RaceSnapshot, RankBy } from "./types";

export type Connection = "idle" | "live" | "reconnecting";

/**
 * Everything the page needs about the race: the server config, the latest snapshot,
 * and start/stop actions. The live part is a browser EventSource, which connects to the
 * backend's SSE endpoint and calls `onmessage` each time the server pushes a new snapshot.
 */
export function useRace() {
  const [config, setConfig] = useState<Config | null>(null);
  const [snapshot, setSnapshot] = useState<RaceSnapshot | null>(null);
  const [connection, setConnection] = useState<Connection>("idle");
  const [error, setError] = useState<string | null>(null);
  const [clockOffset, setClockOffset] = useState(0); // server clock minus our clock, in seconds
  const source = useRef<EventSource | null>(null);

  const closeStream = useCallback(() => {
    source.current?.close();
    source.current = null;
  }, []);

  const watch = useCallback(
    (id: string) => {
      closeStream();
      const stream = new EventSource(`/api/races/${id}/stream`);
      source.current = stream;
      stream.onmessage = (event) => {
        const next = JSON.parse(event.data) as RaceSnapshot;
        setSnapshot(next);
        setClockOffset(next.server_time - Date.now() / 1000);
        setConnection("live");
      };
      // The server sends an "end" event when the race is over. Close so the browser doesn't reconnect forever.
      stream.addEventListener("end", () => {
        closeStream();
        setConnection("idle");
      });
      // Otherwise the browser reconnects by itself; we just say so.
      stream.onerror = () => setConnection("reconnecting");
    },
    [closeStream],
  );

  // On first load: fetch the config, and re-attach to a race that is already running (e.g. after a page refresh).
  useEffect(() => {
    getConfig()
      .then(setConfig)
      .catch(() => setError("Can't reach the race server. Is the backend running on port 8000?"));
    getLatestRace()
      .then((latest) => {
        if (!latest) return;
        setSnapshot(latest);
        setClockOffset(latest.server_time - Date.now() / 1000);
        const basketActive = ["pending", "running", "awaiting_approval"].includes(latest.basket?.status ?? "");
        if (latest.phase === "running" || basketActive) watch(latest.id);
      })
      .catch(() => undefined);
    return closeStream;
  }, [watch, closeStream]);

  const start = useCallback(
    async (items: string[], stores: string[], rankBy: RankBy, postcode?: string) => {
      setError(null);
      try {
        const { id } = await startRace({ items, stores, rank_by: rankBy, postcode: postcode?.trim() || undefined });
        setSnapshot(null);
        watch(id);
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      }
    },
    [watch],
  );

  const stop = useCallback(async () => {
    if (!snapshot) return;
    try {
      await stopRace(snapshot.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, [snapshot]);

  // Phase 1: the pit stop. Building the basket re-opens the live stream, because the race stream closed when the race ended.
  const buildBasket = useCallback(async () => {
    if (!snapshot) return;
    setError(null);
    try {
      await startBasket(snapshot.id);
      watch(snapshot.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, [snapshot, watch]);

  const decide = useCallback(
    async (approve: boolean) => {
      if (!snapshot) return;
      try {
        await decideBasket(snapshot.id, approve);
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      }
    },
    [snapshot],
  );

  const stopBuilding = useCallback(async () => {
    if (!snapshot) return;
    try {
      await stopBasket(snapshot.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, [snapshot]);

  const basketActive = ["pending", "running", "awaiting_approval"].includes(snapshot?.basket?.status ?? "");
  return {
    config, snapshot, connection, error, clockOffset, running: snapshot?.phase === "running", basketActive,
    start, stop, buildBasket, decide, stopBuilding,
  };
}

/** The current time in server seconds. Re-renders 4 times a second while `active`, so race clocks tick smoothly. */
export function useNow(active: boolean, clockOffset: number): number {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setNow(Date.now() / 1000), 250);
    return () => clearInterval(timer);
  }, [active]);
  return now + clockOffset;
}
