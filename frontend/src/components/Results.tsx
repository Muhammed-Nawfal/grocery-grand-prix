import { money, teamColour } from "../lib";
import type { Leaderboard, StoreEntry } from "../types";

const DELIVERY_FLAG = "delivery fee not shown";

/** Podium: P2, P1, P3 side by side, winner raised in the middle. */
function Podium({ ranked, loyalty }: { ranked: StoreEntry[]; loyalty: boolean }) {
  const top = ranked.slice(0, 3);
  const order = [top[1], top[0], top[2]].filter((e): e is StoreEntry => Boolean(e));
  const winnerTotal = loyalty ? top[0]?.loyalty_total_gbp : top[0]?.total_gbp;
  return (
    <ol className="grid grid-cols-3 items-end gap-3" aria-label="Podium">
      {order.map((entry) => {
        const total = loyalty ? entry.loyalty_total_gbp : entry.total_gbp;
        const first = entry.rank === 1;
        const gap = !first && total != null && winnerTotal != null ? total - winnerTotal : null;
        return (
          <li
            key={entry.store_key}
            className={`relative overflow-hidden rounded-2xl border bg-pit p-3 sm:p-4 ${first ? "border-go/50 pb-6 pt-6 shadow-lg shadow-go/10 sm:pt-8" : "border-edge"}`}
          >
            {first && (
              <span className="absolute left-1/2 top-0 -translate-x-1/2 rounded-b-md bg-go px-2 py-0.5 text-[9px] font-extrabold uppercase tracking-widest text-black">
                Race winner
              </span>
            )}
            <div className="flex items-start justify-between">
              <span className={`display text-lg ${first ? "text-go" : "text-muted"}`}>P{entry.rank}</span>
              {first && entry.items_total_gbp != null && ranked[1] && (
                <span className="rounded bg-go/15 px-1.5 py-0.5 text-[10px] font-bold text-go">
                  Saved {money(Math.max(0, (loyalty ? ranked[1].loyalty_total_gbp : ranked[1].total_gbp) ?? 0) - (total ?? 0))}
                </span>
              )}
              {gap != null && <span className="num text-[10px] text-muted">+{money(gap)}</span>}
            </div>
            <div className="mt-2 flex items-center gap-2">
              <span className="display flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-sm text-black" style={{ background: teamColour(entry.store_key) }}>
                {entry.store_name[0]}
              </span>
              <span className="truncate text-sm font-semibold">{entry.store_name}</span>
            </div>
            <div className={`num mt-2 font-black italic ${first ? "text-3xl text-go" : "text-2xl"}`}>{money(total)}</div>
          </li>
        );
      })}
    </ol>
  );
}

/** Item-by-item prices: stores as columns, cheapest highlighted, delivery and total rows underneath. */
function ItemBreakdown({ board, loyalty }: { board: Leaderboard; loyalty: boolean }) {
  const stores = board.entries;
  const ranked = stores.filter((e) => e.rank !== null);
  if (ranked.length === 0) return null;
  const cheapestTotal = ranked[0];
  return (
    <section aria-label="Item-by-item comparison" className="overflow-hidden rounded-2xl border border-edge bg-pit">
      <div className="flex items-start justify-between gap-3 border-b border-edge px-4 py-3">
        <div>
          <h2 className="font-bold">Item-by-item comparison</h2>
          <p className="text-xs text-muted">Prices adjusted to equivalent pack sizes.</p>
        </div>
        <span className="flex items-center gap-1.5 text-xs text-muted"><span className="h-2 w-2 rounded-full bg-go" /> Cheapest price</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-[10px] uppercase tracking-widest text-muted">
            <tr>
              <th className="px-4 py-3">Item</th>
              {stores.map((e) => (
                <th key={e.store_key} className="px-3 py-3 text-center">
                  <span className="mr-1.5 inline-block h-1.5 w-1.5 rounded-full align-middle" style={{ background: teamColour(e.store_key) }} />
                  {e.store_name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-edge">
            {board.items_requested.map((requested, index) => (
              <tr key={requested}>
                <td className="px-4 py-3">{requested}</td>
                {stores.map((entry) => {
                  const line = entry.items[index];
                  if (entry.rank === null && !line?.available) return <td key={entry.store_key} className="px-3 py-3 text-center text-xs text-muted">–</td>;
                  if (!line?.available)
                    return (
                      <td key={entry.store_key} className="px-3 py-3 text-center">
                        <span className="rounded bg-pit-2 px-1.5 py-0.5 text-[10px] font-bold uppercase text-muted">Out of stock</span>
                      </td>
                    );
                  const price = loyalty && line.adjusted_loyalty_price_gbp != null ? line.adjusted_loyalty_price_gbp : line.adjusted_price_gbp;
                  return (
                    <td key={entry.store_key} className={`px-3 py-3 text-center ${line.is_cheapest ? "bg-go/10" : ""}`}>
                      <div className={`num text-base font-extrabold italic ${line.is_cheapest ? "text-go" : ""}`}>{money(price)}</div>
                      {line.is_cheapest && <span className="mt-1 inline-block rounded bg-purple-600 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wide">Cheapest</span>}
                      {line.product_name && <div className="mx-auto mt-0.5 hidden max-w-[150px] truncate text-[11px] text-muted lg:block" title={line.product_name}>{line.product_name}</div>}
                    </td>
                  );
                })}
              </tr>
            ))}
            <tr className="text-muted">
              <td className="px-4 py-3">Delivery fee</td>
              {stores.map((e) => (
                <td key={e.store_key} className="num px-3 py-3 text-center">{e.rank === null ? "–" : e.delivery_fee_gbp == null ? "n/a" : money(e.delivery_fee_gbp)}</td>
              ))}
            </tr>
            <tr className="bg-black/30 font-bold">
              <td className="px-4 py-4 text-[10px] uppercase tracking-widest">Basket total</td>
              {stores.map((e) => {
                const total = loyalty ? e.loyalty_total_gbp : e.total_gbp;
                return (
                  <td key={e.store_key} className={`num px-3 py-4 text-center text-lg font-black italic ${e === cheapestTotal ? "bg-go/10 text-go" : ""}`}>
                    {e.rank === null ? <span className="text-xs font-bold not-italic text-red-300">Not ranked ({e.run_status})</span> : money(total)}
                    {e.rank !== null && !e.complete && <div className="text-[10px] font-normal not-italic text-flag">incomplete</div>}
                  </td>
                );
              })}
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Flags({ board }: { board: Leaderboard }) {
  const notes: string[] = [];
  let deliveryUnknown = false;
  for (const entry of board.entries) {
    for (const flag of [...entry.flags, ...entry.items.flatMap((line) => line.flags)]) {
      if (flag.startsWith(DELIVERY_FLAG)) deliveryUnknown = true;
      else notes.push(`${entry.store_name}: ${flag}`);
    }
  }
  if (deliveryUnknown) notes.push("Delivery fees aren't visible without logging in, so totals are items only.");
  if (notes.length === 0) return null;
  return (
    <ul className="space-y-1 text-xs text-muted">
      {notes.map((note) => (
        <li key={note} className={note.includes("RED FLAG") ? "text-red-300" : ""}>⚑ {note}</li>
      ))}
    </ul>
  );
}

/** The left column of the Results page. The pit stop panel sits beside it (see App.tsx). */
export function Results({ board, raceSeconds }: { board: Leaderboard; raceSeconds: number | null }) {
  const loyalty = board.rank_by === "loyalty";
  const ranked = board.entries.filter((e) => e.rank !== null);
  return (
    <div className="space-y-5">
      <div>
        <p className="text-[10px] font-bold uppercase tracking-[0.25em] text-go">
          ✓ Race complete{raceSeconds != null ? ` in ${Math.floor(raceSeconds / 60)}:${String(Math.floor(raceSeconds % 60)).padStart(2, "0")}` : ""}
        </p>
        <h1 className="mt-1 text-3xl font-extrabold tracking-tight">Results &amp; pit stop</h1>
        <p className="mt-1 text-sm text-muted" aria-live="polite">{board.headline}</p>
      </div>
      {ranked.length > 0 && <Podium ranked={ranked} loyalty={loyalty} />}
      <ItemBreakdown board={board} loyalty={loyalty} />
      <Flags board={board} />
    </div>
  );
}
