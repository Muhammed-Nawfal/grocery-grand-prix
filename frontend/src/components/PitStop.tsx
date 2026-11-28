import { clock, money } from "../lib";
import type { Basket, Leaderboard } from "../types";

interface Props {
  board: Leaderboard;
  basket: Basket | null;
  now: number; // server seconds, ticking: drives the approval countdown
  simulated: boolean;
  error: string | null;
  onBuild: () => void;
  onDecide: (approve: boolean) => void;
  onStop: () => void;
}

const btn = "display rounded-lg px-4 py-2.5 text-sm tracking-wider transition focus:outline-none focus-visible:ring-2 focus-visible:ring-flag disabled:opacity-50";

/**
 * Phase 1, the "pit stop": after the race we build the basket at the winner, in the user's own Chrome,
 * and STOP for their approval. The user pays themselves; nothing here ever checks out.
 */
export function PitStop({ board, basket, now, simulated, error, onBuild, onDecide, onStop }: Props) {
  const winner = board.entries.find((e) => e.store_key === board.winner_key);
  if (!winner) return null;
  const status = basket?.status;

  return (
    <section aria-label="Pit stop" className="overflow-hidden rounded-2xl border border-flag/50 bg-pit">
      <div className="flex items-center justify-between gap-3 border-b border-edge px-4 py-3">
        <h2 className="display text-sm tracking-widest text-flag">Pit stop</h2>
        {simulated && basket && <span className="rounded bg-flag px-2 py-0.5 text-xs font-bold text-black">SIMULATED</span>}
      </div>

      <div className="space-y-3 px-4 py-4">
        {/* 1. Not started (or ended without a basket): offer to start */}
        {(!basket || status === "failed" || status === "rejected" || status === "stopped") && (
          <>
            {status === "failed" && (
              <p role="alert" className="rounded-lg border border-f1/40 bg-f1/10 p-3 text-sm text-red-200">
                The basket could not be built: {basket?.error}
              </p>
            )}
            {status === "failed" && basket?.needs_login && basket.login_url && (
              <p className="text-sm">
                <a href={basket.login_url} target="_blank" rel="noreferrer" className="font-semibold text-flag underline underline-offset-4">
                  Open {basket.store_name} and sign in
                </a>{" "}
                (use the same Chrome the agent drives), then press <span className="font-semibold">Try again</span>.
              </p>
            )}
            {status === "rejected" && <p className="text-sm text-muted">You rejected that basket. Nothing was bought. {basket?.message}</p>}
            {status === "stopped" && <p className="text-sm text-muted">Stopped. Nothing was bought.</p>}
            <p className="text-sm">
              <span className="font-semibold">{winner.store_name}</span> won with <span className="num font-semibold">{money(winner.total_gbp)}</span>.
              Next, an agent adds these items to your basket there, using <span className="font-semibold">your own Chrome</span>, where you are already
              signed in. It then stops for your approval. It never pays.
            </p>
            <ul className="list-disc space-y-0.5 pl-5 text-xs text-muted">
              <li>Chrome must be open, signed in to {winner.store_name}, with remote debugging allowed (see README).</li>
              <li>Your password never reaches us.</li>
            </ul>
            {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
            <button type="button" onClick={onBuild} className={`${btn} bg-flag text-black hover:brightness-110`}>
              {basket ? "Try again" : `Build basket at ${winner.store_name}`}
            </button>
          </>
        )}

        {/* 2. Agent working */}
        {(status === "pending" || status === "running") && basket && (
          <>
            <p className="text-sm" aria-live="polite">
              <span className="mr-2 inline-block h-2 w-2 animate-pulse rounded-full bg-flag align-middle" />
              Pit crew at work in your Chrome at <span className="font-semibold">{basket.store_name}</span>: {basket.message}
              <span className="num ml-2 text-xs text-muted">{basket.steps} steps</span>
            </p>
            <button type="button" onClick={onStop} className={`${btn} border border-edge text-muted hover:text-white`}>Stop</button>
          </>
        )}

        {/* 3. Waiting for the user: THE approval moment */}
        {status === "awaiting_approval" && basket && (
          <>
            <p className="display text-lg leading-snug">Is this basket right? Approve it before you pay.</p>
            <pre className="num whitespace-pre-wrap rounded-lg border border-edge bg-pit-2 p-3 text-sm leading-relaxed">{basket.summary}</pre>
            <p className="text-xs text-muted">
              Nothing has been bought. Approving does not pay: you finish at {basket.store_name} yourself.
              {basket.approval_deadline != null && <> Auto-reject in <span className="num">{clock(Math.max(0, basket.approval_deadline - now))}</span>.</>}
            </p>
            <div className="flex flex-wrap gap-3">
              <button type="button" onClick={() => onDecide(true)} className={`${btn} bg-go text-black hover:brightness-110`}>Approve basket</button>
              <button type="button" onClick={() => onDecide(false)} className={`${btn} border border-f1/60 text-red-200 hover:bg-f1/10`}>Reject</button>
            </div>
          </>
        )}

        {/* 4. Approved */}
        {status === "approved" && basket && (
          <>
            <p className="display text-lg text-go">Basket approved. Nothing has been bought.</p>
            <p className="text-sm text-muted">
              The items are in your {basket.store_name} basket. Open it and pay yourself when you are ready.
            </p>
            {basket.missing.length > 0 && (
              <p role="alert" className="rounded-lg border border-flag/50 bg-flag/10 p-3 text-sm text-flag">
                Not in the basket: {basket.missing.join(", ")}. Add {basket.missing.length === 1 ? "it" : "them"} yourself before paying.
              </p>
            )}
            {basket.result && (
              <ul className="divide-y divide-edge rounded-lg border border-edge text-sm">
                {basket.result.lines.map((line) => (
                  <li key={line.requested} className="flex justify-between gap-3 px-3 py-2">
                    <span>{line.in_basket ? "✓" : "✗"} {line.product_name ?? line.requested}{line.quantity ? ` × ${line.quantity}` : ""}</span>
                    <span className="num">{money(line.price_gbp)}</span>
                  </li>
                ))}
                <li className="num flex justify-between px-3 py-2 font-semibold">
                  <span>Estimated total{basket.result.extra_charges_gbp ? ` (incl. ${money(basket.result.extra_charges_gbp)} extra charge)` : ""}</span>
                  <span>{money(basket.result.estimated_total_gbp)}</span>
                </li>
              </ul>
            )}
            {(basket.basket_url ?? basket.result?.basket_page_url) && (
              <a href={(basket.basket_url ?? basket.result?.basket_page_url) as string} target="_blank" rel="noreferrer" className={`${btn} inline-block bg-go text-black hover:brightness-110`}>
                Open my {basket.store_name} basket
              </a>
            )}
          </>
        )}
      </div>
    </section>
  );
}
