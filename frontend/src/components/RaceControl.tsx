import { Mic } from "./Mic";
import { useEffect, useState } from "react";
import type { Config, RankBy } from "../types";
import { StartLights } from "./Header";

export interface RaceForm {
  itemsText: string;
  stores: string[];
  rankBy: RankBy;
  postcode: string; // optional: lets the agents read the delivery charge for this UK postcode
}

interface SavedList {
  name: string;
  items: string[];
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

// Same shape the server accepts (it normalises the spacing and capitals). Empty is fine: the postcode is optional.
export const postcodeOk = (text: string) => !text.trim() || /^[A-Z]{1,2}[0-9][A-Z0-9]?\s*[0-9][A-Z]{2}$/i.test(text.trim());

export const parseItems = (text: string) => text.split("\n").map((line) => line.trim()).filter(Boolean);

const STORAGE_KEY = "ggp.savedLists";
const loadLists = (): SavedList[] => {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "[]");
  } catch {
    return [];
  }
};
const initials = (name: string) => name.split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();

/** The "grid": hero, saved lists, the shopping list box, the stores on the grid and the start button. */
export function RaceControl({ config, form, onChange, running, error, onStart, onStop }: Props) {
  const items = parseItems(form.itemsText);
  const tooMany = items.length > config.max_items;
  const canStart = !running && items.length > 0 && !tooMany && form.stores.length > 0 && postcodeOk(form.postcode);

  // Saved lists live in this browser only (localStorage), so they work without accounts.
  const [lists, setLists] = useState<SavedList[]>(loadLists);
  const [activeList, setActiveList] = useState<string | null>(null);
  const [naming, setNaming] = useState(false);
  const [newName, setNewName] = useState("");
  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(lists));
    } catch {
      /* storage blocked: lists just won't persist */
    }
  }, [lists]);

  const toggleStore = (key: string) =>
    onChange({ ...form, stores: form.stores.includes(key) ? form.stores.filter((k) => k !== key) : [...form.stores, key] });

  const saveList = () => {
    const name = newName.trim();
    if (!name || items.length === 0) return;
    setLists((prev) => [...prev.filter((l) => l.name !== name), { name, items }]);
    setActiveList(name);
    setNaming(false);
    setNewName("");
  };

  return (
    <section aria-label="Race control" className="space-y-8">
      <div className="flex flex-col items-center pt-6 text-center">
        <StartLights mode="off" />
        <p className="mt-2 text-[10px] font-semibold uppercase tracking-[0.3em] text-muted">Race ready</p>
        <p className="mt-6 inline-flex items-center gap-2 rounded-full border border-f1/40 bg-f1/10 px-4 py-1 text-[11px] font-bold uppercase tracking-[0.2em] text-red-300">
          ✦ AI-powered price comparison
        </p>
        <h1 className="mt-5 text-4xl font-black leading-[1.05] tracking-tight sm:text-6xl">
          Which supermarket
          <br />
          <span className="text-f1">wins your shop?</span>
        </h1>
        <p className="mt-5 max-w-lg text-sm text-muted sm:text-base">
          Drop in your list. Our AI agents race across the UK's biggest supermarkets to build your cheapest basket.
        </p>
      </div>

      <div className="mx-auto max-w-3xl space-y-4">
        <div className="flex items-end justify-between">
          <div>
            <p className="text-[10px] font-bold uppercase tracking-[0.25em] text-f1">Quick strategy</p>
            <h2 className="mt-1 font-bold">Your saved shopping lists</h2>
          </div>
          <button
            type="button"
            disabled={running}
            onClick={() => {
              setActiveList(null);
              onChange({ ...form, itemsText: "" });
            }}
            className="text-[11px] font-bold uppercase tracking-widest text-muted hover:text-white disabled:opacity-50"
          >
            <span className="text-f1">•</span> New list
          </button>
        </div>

        {lists.length > 0 ? (
          <div className="grid gap-3 sm:grid-cols-3">
            {lists.map((list) => {
              const on = activeList === list.name;
              return (
                <div key={list.name} className={`group relative flex items-center gap-3 rounded-xl border p-3 text-left transition ${on ? "border-f1 bg-f1/10" : "border-edge bg-pit hover:border-muted"}`}>
                  <button
                    type="button"
                    disabled={running}
                    onClick={() => {
                      setActiveList(list.name);
                      onChange({ ...form, itemsText: list.items.join("\n") });
                    }}
                    className="flex min-w-0 flex-1 items-center gap-3 text-left"
                  >
                    <span className={`display flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-xs ${on ? "bg-f1" : "bg-pit-2 text-muted"}`}>{initials(list.name)}</span>
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-semibold">{list.name}</span>
                      <span className="block text-xs text-muted">{list.items.length} items</span>
                    </span>
                  </button>
                  <button
                    type="button"
                    aria-label={`Delete ${list.name}`}
                    onClick={() => setLists((prev) => prev.filter((l) => l.name !== list.name))}
                    className="px-1 text-muted hover:text-red-300"
                  >
                    ×
                  </button>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="rounded-xl border border-dashed border-edge p-4 text-center text-sm text-muted">
            No saved lists yet. Write a list below and save it to reuse it next time.
          </p>
        )}

        <div className="rounded-2xl border border-edge bg-pit p-3 sm:p-4">
          <div className="rounded-xl border border-edge bg-asphalt p-4">
            <div className="mb-2 flex items-center justify-between">
              <label htmlFor="shopping-list" className="text-[10px] font-bold uppercase tracking-[0.25em] text-muted">
                Your shopping list
              </label>
              <span className={`text-xs ${tooMany ? "font-semibold text-f1" : "text-muted"}`}>
                {items.length}/{config.max_items} items detected
              </span>
            </div>
            <textarea
              id="shopping-list"
              value={form.itemsText}
              onChange={(e) => onChange({ ...form, itemsText: e.target.value })}
              disabled={running}
              rows={Math.min(8, Math.max(5, items.length + 1))}
              placeholder={"semi skimmed milk 4 pints\nwhite sliced bread 800g\nfree range eggs 6"}
              className="w-full resize-none bg-transparent text-lg leading-8 outline-none placeholder:text-muted/50 disabled:opacity-60"
            />
            <div className="flex flex-wrap items-center gap-3 border-t border-edge pt-2 text-xs text-muted">
              <Mic disabled={running} onItems={(spoken) => onChange({ ...form, itemsText: [form.itemsText.trim(), ...spoken].filter(Boolean).join("\n") })} />
              <span>One item per line, with the size (e.g. “milk 4 pints”).</span>
              <span className="ml-auto">
                {naming ? (
                  <span className="inline-flex gap-2">
                    <input
                      autoFocus
                      value={newName}
                      onChange={(e) => setNewName(e.target.value)}
                      onKeyDown={(e) => e.key === "Enter" && saveList()}
                      placeholder="List name"
                      aria-label="List name"
                      className="w-32 rounded border border-edge bg-pit px-2 py-1 text-white outline-none focus:border-f1"
                    />
                    <button type="button" onClick={saveList} className="font-bold text-white hover:text-f1">Save</button>
                    <button type="button" onClick={() => setNaming(false)} className="hover:text-white">Cancel</button>
                  </span>
                ) : (
                  <button type="button" disabled={items.length === 0} onClick={() => setNaming(true)} className="font-semibold hover:text-white disabled:opacity-40">
                    Save list
                  </button>
                )}
              </span>
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="mb-2 text-[10px] font-bold uppercase tracking-[0.25em] text-muted">Agents on the grid</p>
              <div className="flex flex-wrap gap-2" role="group" aria-label="Supermarkets">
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
                      {on ? "✓ " : ""}{store.name}
                    </button>
                  );
                })}
              </div>
              {config.postcode_supported && (
                <div className="mt-3">
                  <label htmlFor="postcode" className="mb-1 block text-[10px] font-bold uppercase tracking-[0.25em] text-muted">
                    Delivery postcode <span className="font-normal normal-case tracking-normal">(optional)</span>
                  </label>
                  <input
                    id="postcode"
                    value={form.postcode}
                    onChange={(e) => onChange({ ...form, postcode: e.target.value.toUpperCase() })}
                    disabled={running}
                    maxLength={9}
                    autoComplete="postal-code"
                    placeholder="SW1A 1AA"
                    aria-invalid={!postcodeOk(form.postcode)}
                    aria-describedby="postcode-hint"
                    className={`w-36 rounded-lg border bg-asphalt px-3 py-2 text-sm outline-none placeholder:text-muted/50 disabled:opacity-60 ${
                      postcodeOk(form.postcode) ? "border-edge focus:border-f1" : "border-f1"
                    }`}
                  />
                  <p id="postcode-hint" className={`mt-1 text-xs ${postcodeOk(form.postcode) ? "text-muted" : "text-red-300"}`}>
                    {postcodeOk(form.postcode)
                      ? "Agents read each store's delivery charge for this postcode. Only the postcode is used, and it is not stored."
                      : "That doesn't look like a UK postcode, for example SW1A 1AA."}
                  </p>
                </div>
              )}
              <div className="mt-3 inline-flex overflow-hidden rounded-lg border border-edge text-xs" role="group" aria-label="Rank by">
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
            </div>

            <div className="flex gap-2">
              {running && (
                <button type="button" onClick={onStop} className="display rounded-xl border border-edge px-5 py-3 text-sm hover:border-f1 hover:text-f1">
                  Stop
                </button>
              )}
              <button
                type="button"
                onClick={onStart}
                disabled={!canStart}
                className="display rounded-xl bg-f1 px-8 py-3 text-sm shadow-lg shadow-f1/30 transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-40"
              >
                {running ? "Racing…" : "Start the race →"}
              </button>
            </div>
          </div>
        </div>

        <div className="text-center">
          <button
            type="button"
            disabled={running}
            onClick={() => {
              setActiveList(null);
              onChange({ ...form, itemsText: config.default_items.join("\n") });
            }}
            className="text-xs text-muted hover:text-white disabled:opacity-50"
          >
            ✦ Try demo list
          </button>
        </div>

        {error && (
          <p role="alert" className="rounded-lg border border-f1/40 bg-f1/10 px-3 py-2 text-sm text-red-200">
            {error}
          </p>
        )}

        <p className="pt-4 text-center text-[10px] font-semibold uppercase tracking-[0.2em] text-muted">
          No purchase without approval &nbsp;·&nbsp; Prices checked live &nbsp;·&nbsp; No account needed
        </p>
      </div>
    </section>
  );
}
