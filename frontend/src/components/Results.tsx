import { money, teamColour } from "../lib";
import type { Leaderboard, StoreEntry } from "../types";

const DELIVERY_FLAG = "delivery fee not shown";

/** The cheapest three stores on a podium: 2nd, 1st, 3rd, with the winner in the middle. */
function Podium({ ranked, loyalty }: { ranked: StoreEntry[]; loyalty: boolean }) {
  const top = ranked.slice(0, 3);
  const order = [top[1], top[0], top[2]].filter((e): e is StoreEntry => Boolean(e));
  const heights: Record<number, string> = { 1: "h-32", 2: "h-24", 3: "h-16" };
  return (
    <ol className="mx-auto flex max-w-xl items-end justify-center gap-2 sm:gap-3" aria-label="Podium">
      {order.map((entry) => {
        const total = loyalty ? entry.loyalty_total_gbp : entry.total_gbp;
        const first = entry.rank === 1;
        return (
          <li key={entry.store_key} className="flex flex-1 flex-col items-center">
            <div className="mb-1 text-center">
              <div className="display text-base leading-tight sm:text-lg">{entry.store_name}</div>
              <div className={`num font-bold ${first ? "text-2xl text-flag" : "text-lg"}`}>{money(total)}</div>
            </div>
            <div
              className={`flex w-full items-start justify-center rounded-t-lg border-t-4 bg-pit-2 pt-2 ${heights[entry.rank ?? 3]}`}
              style={{ borderColor: teamColour(entry.store_key) }}
            >
              <span className={`display text-3xl ${first ? "text-flag" : "text-muted"}`}>{entry.rank}</span>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function StandingsTable({ board, loyalty }: { board: Leaderboard; loyalty: boolean }) {
  const showLoyaltyColumn = board.entries.some((e) => e.has_loyalty_prices);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs uppercase tracking-wide text-muted">
          <tr>
            <th className="px-2 py-2 sm:px-3">Pos</th>
            <th className="px-2 py-2 sm:px-3">Store</th>
            <th className="px-2 py-2 sm:px-3">Items</th>
            <th className="px-2 py-2 text-right sm:px-3">Total</th>
            {showLoyaltyColumn && <th className="px-2 py-2 text-right sm:px-3">With card</th>}
          </tr>
        </thead>
        <tbody className="divide-y divide-edge">
          {board.entries.map((entry) => {
            const ranked = entry.rank !== null;
            return (
              <tr key={entry.store_key} className={ranked ? "" : "bg-f1/10"}>
                <td className="display px-2 py-2.5 text-lg sm:px-3">{entry.rank ?? "–"}</td>
                <td className="px-2 py-2.5 sm:px-3">
                  <span className="mr-2 inline-block h-3 w-1.5 rounded align-middle" style={{ background: teamColour(entry.store_key) }} />
                  <span className="font-semibold">{entry.store_name}</span>
                  {!ranked && <div className="text-xs font-bold uppercase text-red-300">not ranked ({entry.run_status})</div>}
                </td>
                <td className="num px-2 py-2.5 sm:px-3">
                  {ranked ? `${entry.items_found}/${entry.items_requested}` : "–"}
                  {ranked && !entry.complete && <div className="text-xs text-flag">incomplete</div>}
                </td>
                <td className={`num px-2 py-2.5 text-right font-bold sm:px-3 ${ranked && !loyalty ? "text-white" : "text-muted"}`}>{money(entry.total_gbp)}</td>
                {showLoyaltyColumn && (
                  <td className={`num px-2 py-2.5 text-right font-bold sm:px-3 ${loyalty ? "text-white" : "text-muted"}`}>
                    {entry.has_loyalty_prices ? `${money(entry.loyalty_total_gbp)}` : "–"}
                    {entry.has_loyalty_prices && entry.loyalty_scheme && <span className="ml-1 text-xs font-normal text-muted">{entry.loyalty_scheme}</span>}
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** Item-by-item prices, with the cheapest in green. */
function ItemBreakdown({ board }: { board: Leaderboard }) {
  const ranked = board.entries.filter((e) => e.rank !== null);
  if (ranked.length === 0) return null;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs uppercase tracking-wide text-muted">
          <tr>
            <th className="px-2 py-2 sm:px-3">Item</th>
            {ranked.map((e) => (
              <th key={e.store_key} className="px-2 py-2 text-right sm:px-3">{e.store_name}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-edge">
          {board.items_requested.map((requested, index) => (
            <tr key={requested}>
              <td className="px-2 py-2.5 sm:px-3">{requested}</td>
              {ranked.map((entry) => {
                const line = entry.items[index];
                if (!line?.available) return <td key={entry.store_key} className="px-2 py-2.5 text-right text-muted sm:px-3">not found</td>;
                return (
                  <td key={entry.store_key} className="px-2 py-2.5 text-right sm:px-3">
                    <div className={`num font-semibold ${line.is_cheapest ? "text-go" : ""}`}>
                      {line.is_cheapest && <span aria-label="cheapest">★ </span>}
                      {money(line.adjusted_price_gbp)}
                    </div>
                    {/* The product name is a nice-to-have: hidden on phones, where there is no room. */}
                    {line.product_name && <div className="ml-auto hidden max-w-[220px] truncate text-xs text-muted sm:block" title={line.product_name}>{line.product_name}</div>}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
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
    <ul className="space-y-1 px-3 pb-3 text-xs text-muted">
      {notes.map((note) => (
        <li key={note} className={note.includes("RED FLAG") ? "text-red-300" : ""}>⚑ {note}</li>
      ))}
    </ul>
  );
}

export function Results({ board }: { board: Leaderboard }) {
  const loyalty = board.rank_by === "loyalty";
  const ranked = board.entries.filter((e) => e.rank !== null);
  return (
    <section aria-label="Results" className="overflow-hidden rounded-2xl border border-edge bg-pit">
      <div className="border-b border-edge px-4 py-3">
        <h2 className="display text-sm tracking-widest text-muted">Results</h2>
        <p className="display mt-1 text-xl leading-snug sm:text-2xl" aria-live="polite">{board.headline}</p>
      </div>
      {ranked.length > 0 && (
        <div className="border-b border-edge bg-gradient-to-b from-pit-2/60 to-transparent px-4 pb-0 pt-5">
          <Podium ranked={ranked} loyalty={loyalty} />
        </div>
      )}
      <StandingsTable board={board} loyalty={loyalty} />
      <div className="border-t border-edge">
        <ItemBreakdown board={board} />
      </div>
      <Flags board={board} />
    </section>
  );
}
