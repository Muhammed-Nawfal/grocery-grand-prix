# Grocery Grand Prix

**Paste a shopping list. AI agents race across UK supermarket websites, find the real price of every item, and build the basket at the cheapest store. You approve it. Nothing is ever bought.**

Built for the H Company Computer Use Hackathon, London, 28 November 2026.

## Screenshots

**The race:** one H agent per supermarket, live in its own lane, with a timing tower and team radio.

![The race in progress](docs/race.png)

**The chequered flag:** every store has finished and collected its prices.

![The race is over](docs/race_results.png)

**Results and pit stop:** the podium, an item-by-item comparison adjusted to equivalent pack sizes, and the approval step before any basket is built.

![Results, podium and pit stop](docs/Podium.png)

<!-- TODO: add an incident screenshot (incident panel and the alert in incident.io), e.g. ![Incident](docs/incident.png) -->

---

## The problem

Food prices are the top worry for 91% of UK adults (FSA tracker, 2026), and comparing supermarkets by hand means opening several websites, searching every item, and doing the sums yourself. Existing comparison sites compare single items only. They do not build your real basket, add delivery fees or minimum spend, or handle out of stock substitutes.

## Why computer use is essential

- **UK supermarkets have no public API** for search or baskets.
- **Unofficial, reverse engineered APIs exist** (for example `uk-grocery-cli`), but they break whenever a site changes and may breach store terms.
- **Our agents look at the screen like a person.** They search, read the page, click, and read the basket. A site redesign does not break them, because they do not depend on hidden endpoints or page markup.
- Adding to a basket needs a signed-in account, so the basket step runs in the shopper's own Chrome. Their password never reaches us or H.

## How it works

1. **The race (Phase 1, read only).** One H agent per supermarket runs in parallel in a cloud browser. Each searches every item on your list and returns a structured answer: product, pack size, price, loyalty price, unit price, stock, and a reason if it had to substitute. Nobody logs in.
2. **The comparison.** Our own code (not the agents) works out the winner: sizes are parsed and prices scaled to equivalent pack sizes, unit prices computed, delivery fees and minimum spend added when known, and standard and loyalty-card totals shown side by side. Stores with a full basket rank above incomplete ones.
3. **The pit stop (Phase 2, needs your approval).** One agent builds the basket at the winning store in your own Chrome, reads the basket back, then calls our `request_approval` tool. That tool **waits until you click Approve or Reject** in the app (it auto-rejects after 3 minutes). The agent is told to stop before checkout. It never pays, never submits an order, and never enters payment or delivery details.
4. **Incidents.** If a store blocks us or an agent fails, the app opens an incident and works through it on screen: retry on a new session, then a search fallback limited to the store's official site (prices shown as estimates), then "needs a human". Every step goes on a timeline you can open. Each incident is also sent to **incident.io** as an alert, and a resolved update follows if the store recovers.
5. **Product memory.** After a store finishes, we remember which product page each item was at (never the price). The next race starts the agent on that page, falling back to search if it is gone or out of stock. The UI shows the steps this saved.
6. **Voice.** A mic button turns speech into your list using ElevenLabs speech-to-text. You can edit the text before racing.

### Nothing is ever purchased

Phase 1 is read only. Phase 2 stops at the approval step, before checkout. The code and the agent instructions forbid clicking checkout or pay, booking a delivery slot, and entering card or address details. **You always pay yourself.**

## Architecture

```mermaid
flowchart LR
  UI["React UI<br/>list, live race lanes,<br/>leaderboard, Approve"] <-- "SSE (live state)" --> API["FastAPI orchestrator"]
  API -- "one session per store, in parallel" --> H["H Agents API<br/>cloud browsers"]
  H --> S1["Sainsbury's"]
  H --> S2["Asda"]
  H --> S3["Morrisons"]
  H --> S4["Tesco / Aldi"]
  API -- "Phase 2: basket build, then waits for Approve" --> CH["Your own Chrome<br/>(local bridge)"]
  API -- "red flag: alert and resolved" --> II["incident.io"]
  UI -- "audio" --> API
  API -- "speech to text" --> EL["ElevenLabs"]
```

| Part | File |
|---|---|
| Per-store agent runs, retries, search fallback | `backend/agents.py` |
| Parallel race, command line runner | `backend/race.py` |
| Size parsing, unit prices, totals, leaderboard | `backend/compare.py` |
| Store settings (add a store by adding one entry) | `backend/stores.py` |
| Basket build and the approval tool | `backend/basket.py` |
| Incidents (timeline, outcomes) | `backend/incidents.py` |
| incident.io client | `backend/alerts.py` |
| Product memory | `backend/memory.py` |
| Voice input | `backend/voice.py` |
| API and live SSE stream | `backend/main.py` |
| Scripted fake agents (no credits) | `backend/simulation.py` |
| React UI | `frontend/src/` |

## Run it

You need Python 3.12, Node 20 or newer, and an H API key from <https://platform.hcompany.ai/settings/api-keys>.

**1. Backend**

```bash
cd backend
python -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # then edit .env: at least HAI_API_KEY
.venv/bin/uvicorn main:app --port 8000
```

**2. Frontend** (in a second terminal)

```bash
cd frontend
npm install
npm run dev                 # open http://localhost:5173
```

A real race spends H credits and takes about 2 to 4 minutes. To try the interface for free, start the backend with scripted stand-in agents. A yellow "SIMULATED RACE" banner is shown so fake data can never pass for real:

```bash
SIMULATE=1 .venv/bin/uvicorn main:app --port 8000
```

You can also race from the command line, for example `.venv/bin/python race.py --stores sainsburys asda`.

### One-time setup for the basket build (Phase 2)

The basket is built in **your own Chrome**, so you stay signed in and your password is never shared:

1. Use **Chrome 144 or newer**.
2. Open `chrome://inspect/#remote-debugging` and tick **Allow remote debugging**.
3. Keep Chrome open and **sign in to the supermarket** you expect to win (a free test account is fine).
4. After a race, press **Build basket** at the winning store on the Results page. Then review the basket in the app and press Approve or Reject.

### Environment variables

Set these in `backend/.env` (see `backend/.env.example`). **Never commit `.env`.**

| Name | Needed | Purpose |
|---|---|---|
| `HAI_API_KEY` | yes | H Agents API |
| `USE_GB_PROXY` | no | route the cloud browser through a UK residential IP |
| `DELIVERY_POSTCODE` | no | only if a store insists on a postcode before showing prices |
| `H_AGENT`, `MAX_TIME_S`, `MAX_STEPS` | no | agent choice and per-store budgets |
| `BLOCK_ATTEMPTS`, `SEARCH_FALLBACK` | no | retry and fallback behaviour when a store blocks us |
| `BASKET_MAX_TIME_S`, `BASKET_MAX_STEPS`, `APPROVAL_TIMEOUT_S` | no | basket build budgets and approval wait |
| `INCIDENT_IO_URL`, `INCIDENT_IO_TOKEN` | for alerts | incident.io HTTP alert source URL and bearer token |
| `ELEVENLABS_API_KEY` | for voice | ElevenLabs speech-to-text |
| `PRODUCT_MEMORY` | no | set to `0` to switch product memory off |
| `SIMULATE` | no | set to `1` for scripted fake agents |

Check the incident.io connection with `cd backend && .venv/bin/python alerts.py`, which sends one clearly labelled test alert and prints the HTTP status.

### Tests

```bash
cd backend
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests -q      # 120 tests, no network or credits needed
cd ../frontend && npm run build          # type-check and production build
```

## Honest limits

- Some stores' bot protection blocks cloud browsers some of the time (Tesco is the most intermittent). That is exactly what the incident system and the clearly labelled search fallback are for. Estimated prices are always marked as estimates.
- Delivery fees are usually only shown for a postcode, so totals are items only unless you enter one.
- Aldi's website lists prices but has no online basket, so Aldi can be priced but not built.
- Races and incidents are held in memory and are lost when the server restarts.
- Not built: database persistence, a verifier agent, cloud hosting.

## Sponsors and tools used

- **H Company**: Agents API and cloud browsers, `hai-agents` SDK, custom tools, structured answers.
- **incident.io**: alerts for blocked or failed agents, with resolved updates.
- **ElevenLabs**: speech-to-text for the voice input.

Stack: React, TypeScript, Vite, Tailwind CSS, FastAPI, Pydantic, asyncio, Server-Sent Events, httpx.
