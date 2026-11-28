import type { Config, RankBy } from "../types";

export interface RaceForm {
  itemsText: string;
  stores: string[];
  rankBy: RankBy;
}

interface Props {
  config: Config;
  form: RaceForm;
  onChange: (form: RaceForm) => void;
  running: boolean;
  error: string | null;
  onStart: () => void;
  onStop: () => void;
}

export const parseItems = (text: string) => text.split("\n").map((line) => line.trim()).filter(Boolean);

/** The "pit wall": where you enter the shopping list, pick the stores and start the race. */
export function RaceControl({ config, form, onChange, running, error, onStart, onStop }: Props) {
  const items = parseItems(form.itemsText);
  const tooMany = items.length > config.max_items;
  const canStart = !running && items.length > 0 && !tooMany && form.stores.length > 0;

  const toggleStore = (key: string) =>
    onChange({ ...form, stores: form.stores.includes(key) ? form.stores.filter((k) => k !== key) : [...form.stores, key] });

  return (
    <section aria-label="Race control" className="rounded-2xl border border-edge bg-pit p-4">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="display text-sm tracking-widest text-muted">Pit wall</h2>
        <span className={`text-xs ${tooMany ? "font-semibold text-f1" : "text-muted"}`}>
          {items.length}/{config.max_items} items
        </span>
      </div>

      <label htmlFor="shopping-list" className="sr-only">
        Shopping list, one item per line
      </label>
      <textarea
        id="shopping-list"
        value={form.itemsText}
        onChange={(e) => onChange({ ...form, itemsText: e.target.value })}
        disabled={running}
        rows={Math.min(8, Math.max(4, items.length + 1))}
        placeholder={"semi skimmed milk 4 pints\nwhite sliced bread 800g\nfree range eggs 6"}
        className="w-full resize-none rounded-lg border border-edge bg-asphalt p-3 text-sm leading-6 outline-none focus:border-f1 disabled:opacity-60"
      />
      <p className="mt-1 text-xs text-muted">One item per line, with the size (e.g. “milk 4 pints”). Five items or fewer keeps the race quick.</p>

      <div className="mt-4 flex flex-wrap items-center gap-2" role="group" aria-label="Supermarkets">
        {config.stores.map((store) => {
          const on = form.stores.includes(store.key);
          return (
            <button
              key={store.key}
              type="button"
              aria-pressed={on}
              disabled={running}
              onClick={() => toggleStore(store.key)}
              className={`rounded-full border px-3 py-1 text-sm font-semibold transition disabled:opacity-60 ${
                on ? "border-f1 bg-f1/15 text-white" : "border-edge text-muted hover:text-white"
              }`}
            >
              {store.name}
            </button>
          );
        })}
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-4">
        <div className="inline-flex overflow-hidden rounded-lg border border-edge text-sm" role="group" aria-label="Rank by">
          {(["standard", "loyalty"] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              aria-pressed={form.rankBy === mode}
              disabled={running}
              onClick={() => onChange({ ...form, rankBy: mode })}
              className={`px-3 py-1.5 disabled:opacity-60 ${form.rankBy === mode ? "bg-pit-2 font-semibold text-white" : "text-muted"}`}
            >
              {mode === "standard" ? "Standard prices" : "With loyalty card"}
            </button>
          ))}
        </div>

        <div className="ml-auto flex gap-2">
          {running ? (
            <button
              type="button"
              onClick={onStop}
              className="display rounded-lg border border-edge px-5 py-2 text-sm hover:border-f1 hover:text-f1"
            >
              Stop
            </button>
          ) : null}
          <button
            type="button"
            onClick={onStart}
            disabled={!canStart}
            className="display rounded-lg bg-f1 px-6 py-2 text-sm text-white shadow-lg shadow-f1/20 transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {running ? "Racing…" : "Start race"}
          </button>
        </div>
      </div>

      {error && (
        <p role="alert" className="mt-3 rounded-lg border border-f1/40 bg-f1/10 px-3 py-2 text-sm text-red-200">
          {error}
        </p>
      )}
    </section>
  );
}
