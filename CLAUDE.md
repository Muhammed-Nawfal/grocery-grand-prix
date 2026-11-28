# Grocery Grand Prix

Hackathon project for the H Company Computer Use Hackathon, London, Sat 28 Nov 2026.
Theme: "How can AI agents improve the customer experience?"
**Submissions close 16:00 sharp** at showcase.hcompany.ai/submit.

## The product (one line)
Paste a shopping list. H computer use agents race across UK supermarket websites in parallel, find the real price of every item, and build the basket at the cheapest store. The user approves before checkout.

## The problem
- Food prices are the top concern for 91% of UK adults (FSA tracker, 2026).
- UK supermarkets have no official public APIs for search or baskets.
- Comparison sites (e.g. Trolley.co.uk) compare item prices only. They do not build your real basket, add delivery fees or minimum spend, or handle out of stock substitutes.
- Unofficial reverse engineered grocery APIs exist (e.g. uk-grocery-cli) but break whenever sites change and may breach store terms. Our agents look at the screen like a human, so redesigns do not break them. This is our answer if judges ask "could this be done without computer use?"

## Judging criteria (optimise for these)
- 25% Use of computer use
- 25% Technical execution and reliability
- 20% Usefulness and impact
- 15% Originality and innovation
- 10% UX and user control
- 5% Demo clarity and Q&A

Reliability matters as much as computer use. A demo that works every time beats a flashy one that breaks.

## Tech stack
- **Frontend:** React + TypeScript (Vite), Tailwind CSS, browser EventSource for live updates.
- **Backend:** Python + FastAPI, `hai-agents` (H Python SDK), Pydantic for answer schemas, asyncio for parallel sessions, Server-Sent Events to the frontend, httpx for outgoing calls.
- **Storage:** Supabase (Postgres).
- **Agents:** H Agents API, cloud browser. Pre-built agent `h/web-surfer-flash` (fallback `h/web-surfer-pro`).
- The developer is strongest in React/TypeScript/Java and less fluent in Python. Keep the Python simple, well commented, and explain non-obvious parts.

## H Agents API: key facts (VERIFY against docs before coding)
- Docs index: https://hub.hcompany.ai/llms.txt (read the relevant pages first, do not guess signatures).
- Install: `pip install hai-agents`. Get API key at platform.hcompany.ai.
- API key env var: `HAI_API_KEY` (confirmed in the official demos repo). Export it in the shell too, since the H MCP server reads it from the environment, not `.env`.
- H's official Claude Code skill is installed (`/hai-agents`). Use it to scaffold SDK code.
- Most relevant examples in github.com/hcompai/agents-api-demos/examples: `add_to_cart` (agent adds item to basket), `product_availability` (price + stock on a retailer site, typed answer), `counterfeit_detection` (custom tools, step and time budgets). Copy their patterns.
- Basic call (Python):
  ```python
  from hai_agents import Client
  client = Client()
  result = client.run_session(agent="h/web-surfer-flash", messages="task...", tools=[my_fn])
  print(result.answer)
  ```
- `run_session` blocks; `start_session` is interactive. Session terminal states: completed, failed, timed_out, interrupted.
- Structured output: pass a schema (`answer_schema` in Python). See https://hub.hcompany.ai/agents-api/structured-output.md
- Custom tools: pass Python functions via `tools`; schema comes from signature + docstring. The SDK runs the function while the program waits on the session. Execution is at least once, so make side effecting tools idempotent. See https://hub.hcompany.ai/agents-api/custom-tools.md
- There is NO built in approval pause. We implement approval ourselves: the tool function waits until the user clicks Approve in our UI.
- Progress: webhooks or the `changes` long poll endpoint.
- Browser config incl. proxies: https://hub.hcompany.ai/agents-api/browser/configuration.md (`network.managed_proxy` with `pool: residential`, `country: GB` helps with sites that block datacenter IPs). Developer is handling bot protection separately; just make it configurable.
- Concurrency: 3 parallel sessions by default on the free plan. Can be raised to 10 by asking an H mentor with the org ID.
- Starter code: https://github.com/hcompai/agents-api-demos
- Pin the SDK: `hai-agents>=1.4.0` (the demos repo requires 1.4.0+).
- Subagents option: an agent can delegate to subagents that run in parallel (e.g. one per store). See https://hub.hcompany.ai/agents-api/multi-agent.md. Plain asyncio with one session per store is fine too; pick whichever is simpler.

## Practical gotchas (read before building)
- **Parallelism:** `run_session` BLOCKS. Inside FastAPI/asyncio, do not call it directly in the event loop. Use the SDK's async client if it has one, otherwise `asyncio.to_thread(...)`, or `start_session` + the `changes` long poll. Check the docs.
- **Progress updates:** prefer the `changes` long poll locally. Webhooks need a public URL (only use them if deployed or tunnelled).
- **Timeouts and budgets:** set a per session time/step budget (see `counterfeit_detection` example). A stuck store must not stall the race; mark it timed out and continue.
- **Approval tool waits:** `request_approval` blocks while the user decides. Give Phase 2 a generous time budget, and auto reject after a set wait (e.g. 3 minutes) so the session ends cleanly.
- **Browser mode:** use `visual` mode (default) so the agent can click and type. Set `markdown: true` so it also gets page text, which improves price extraction accuracy. `text` mode is read only and cannot type into search boxes.
- **Save steps:** Phase 1 agents may start directly from each store's search results URL for an item instead of the homepage, to cut steps and failure points. Still visual mode.
- **Loyalty prices:** Clubcard / Nectar prices are likely visible without logging in. Verify on the first test.
- **Do NOT use desktop mode (`h/holo-desktop`) for the race:** only one agent can drive a machine at a time. Use the cloud browser for parallel sessions.
- **Session links:** check whether a session exposes a live view or replay URL. If yes, show it in each UI lane and use it as `source_url` in incident.io alerts.
- **Concurrency maths:** Phase 1 stores + retries + Phase 2 + verifier + test runs all count against the parallel session limit.

## Architecture
```
React UI (list input, live race lanes, leaderboard, approve button)
   ^  SSE
   |
FastAPI orchestrator
   1. Normalise list
   2. Start one H session per supermarket in parallel (Phase 1)
   3. Collect structured results, compare
   4. Build basket at winner only (Phase 2) -> request_approval tool
   5. Any block / timeout / failure -> incident.io alert
   6. Save races + results to Supabase
   |
H Agents API (cloud browsers): Tesco | Sainsbury's | Asda | (Morrisons as 4th once concurrency raised)
```

## Workflow
### Phase 1: price race (read only, no login, parallel)
Each store agent searches every list item and returns structured data. It does NOT add to basket. This is the visual "race".

### Phase 2: basket build (winner only)
One agent adds the items to the basket at the cheapest store, then calls `request_approval` and STOPS BEFORE CHECKOUT. Never pay. Never submit an order.

**Login:** adding to a basket most likely requires being signed in. The developer will create a test account at each store in advance. Use a **browser profile** (saved cookies, session starts signed in) or a **vault** (H fills the login form; the agent never sees the password; supports TOTP). SMS/email codes can be handled with the `otp_tool` custom tool. See https://hub.hcompany.ai/agents-api/browser/configuration.md. Only one session can write to a browser profile at a time.

Why split: four full baskets is slow and fragile. Racing on prices then building one basket gives the same wow with far less failure risk.

## Agent task rules (put in the prompt)
- Match the requested size. Pick the cheapest own brand option unless a brand is named.
- Record loyalty prices (Clubcard / Nectar) separately from standard price.
- If out of stock, pick the closest substitute and explain why.
- If blocked by captcha or bot protection, call `report_blocked(store, step)` and stop.
- Accept cookie banners. Do not log in during Phase 1.
- Return data only in the answer schema.

## Answer schema (per store, Pydantic)
- store: str
- items: list of
  - requested: str
  - product_name: str
  - size: str
  - price_gbp: float
  - loyalty_price_gbp: float | None
  - unit_price: str (e.g. "£0.60/litre")
  - in_stock: bool
  - substitute_reason: str | None
  - product_url: str
- delivery_fee_gbp: float | None
- minimum_spend_gbp: float | None
- notes: str | None

## Custom tools
- `report_blocked(store: str, step: str)` -> sends incident.io alert, marks lane as "red flag".
- `request_approval(store: str, basket_summary: str)` -> pushes approval request to UI via SSE, waits for user decision, returns approved / rejected.
- (optional) `choose_substitute(item: str, options: list[str])` -> user picks.

## Comparison logic (fairness layer)
- Normalise to unit price (per litre / kg / item) so different pack sizes compare fairly.
- Total = items + delivery fee. Flag if below minimum spend.
- Show two totals: standard and with loyalty card.
- Flag mismatches clearly (e.g. "Asda only had 2 pints, used 2 x 2 pints").

## incident.io (reliability layer, P1)
- Create alert via HTTP source: `POST https://api.incident.io/v2/alert_events/http/{alert_source_config_id}` with bearer API key.
- Body fields: `title`, `description`, `status` ("firing" / "resolved"), `deduplication_key` (e.g. `{race_id}-{store}`), `metadata`, `source_url` (link to H session).
- Fire on: session failed / timed_out, `report_blocked` called, verifier price mismatch.
- The alert source must be configured in the incident.io dashboard first (ask the incident.io team on site for access).
- Demo: deliberately trigger one failure so the alert appears live. Theme: "red flag" on the race track.
- Pitch framing: our agents shop one basket at a time on behalf of a real user, like a person would. Not mass scraping. Agents survive site redesigns; when something truly breaks (blocked, site down, timeout) incident.io tells us before users notice.

## Supabase tables (suggested)
- `races` (id, created_at, list_json, status, winner_store)
- `store_results` (id, race_id, store, status, total_gbp, loyalty_total_gbp, delivery_fee_gbp, session_id, raw_json)
- `alerts` (id, race_id, store, type, message, created_at)

## Sponsors (only where it genuinely helps)
- incident.io: P1 (above).
- ElevenLabs: P2. Voice input ("I need milk, eggs, pasta") and voice output ("Asda wins by £4.20"). Participants get 1 month Creator free.
- Cognee: P2. Memory of user brand preferences, accepted/rejected substitutes, and cached product matches per store (faster, more reliable repeat runs). Python library, plugs into FastAPI.
- AWS: P2. Host backend (e.g. App Runner) and frontend (e.g. Amplify) at the end. Do NOT run browsers on AWS (datacenter IPs get blocked).
- Zendesk: skip (no natural fit).

## UI theme
Formula 1 race. Supermarkets are cars on a track (one lane each), live position updates, leaderboard, podium for the cheapest three, "red flag" when an agent is blocked, "pit stop" when waiting for user approval. Developer has UI ideas; build backend first.

## Priority list
**P0 (nothing works without these)**
1. One H session on Tesco returns structured prices for 3 items. DO THIS FIRST.
2. Parallel sessions across 3 stores.
3. Comparison logic + leaderboard data.
4. Basic React UI with live lane status via SSE.

**P1 (makes it win)**
5. Phase 2 basket build at winner + `request_approval`.
6. incident.io alerts + one deliberate failure for the demo.
7. Raise concurrency to add a 4th store.
8. Supabase persistence.

**P2 (polish)**
9. ElevenLabs voice.
10. Cognee memory.
11. AWS deploy.
12. Verifier agent that re-checks the winner's top 3 prices.

## Schedule
- until 12:30: P0 step 1 (single store test with schema)
- 12:30 to 13:30: parallel orchestrator + comparison
- 13:30 to 14:30: React race UI + SSE
- 14:30 to 15:15: basket build, approval, incident.io
- 15:15 to 15:40: one P2 item (voice preferred) or polish
- 15:40 to 16:00: record backup demo video, submit

## Guardrails
- Never complete checkout or payment.
- Phase 1 is read only.
- Demo list: 5 items max (agents take time per item).
- Keep secrets in `.env` (H key, Supabase keys, incident.io key + alert source id, ElevenLabs key). Never commit `.env`.
- Handle every session ending in failed / timed_out gracefully: mark the lane, alert, keep the race going with the remaining stores.

## Submission checklist (showcase.hcompany.ai/submit, before 16:00)
- Public GitHub repo with a clear README: problem, how it works, architecture diagram, why computer use is essential (no official APIs, unofficial APIs break on redesigns, agents adapt), how to run it, sponsors used.
- Short demo video (record a full successful run as backup in case the live demo fails).
- Screenshots of the race UI and an incident.io alert.
- No secrets in the repo.

## Suggested structure
```
grocery-grand-prix/
  backend/
    main.py            # FastAPI app, routes, SSE
    agents.py          # H session runners, prompts, custom tools
    schemas.py         # Pydantic answer schemas
    compare.py         # unit price normalisation + totals
    alerts.py          # incident.io client
    db.py              # Supabase client
    requirements.txt
    .env.example
  frontend/
    (Vite React TS app)
  CLAUDE.md
```

## First task for Claude Code
Read the H docs pages linked above (structured output, custom tools, sessions, browser configuration). Then create `backend/` with a minimal script that runs ONE `h/web-surfer-flash` session on tesco.com searching for: "semi skimmed milk 4 pints", "white sliced bread 800g", "free range eggs 6", returning results in the answer schema. Print the result. Confirm it works before building anything else.
