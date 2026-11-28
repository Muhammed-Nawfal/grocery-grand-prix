"""Product memory: remember WHICH product each store sold us last time, so the next race can go straight to it.

What is saved, per store and per shopping-list item: the product name, the pack size and the product page URL.
NEVER the price: prices change daily, and a remembered price would be a stale (wrong) answer. The agent still
opens the page and reads today's price itself.

How it is used:
  * Before a race, agents.build_task asks lookup() for each item. A remembered URL becomes the agent's starting
    page, with the search URL kept as the fallback.
  * After a store finishes, remember_run() saves what the agent found. A product that is missing or out of stock
    is forgotten, and whatever the agent found through search overwrites the old entry.
  * Step counts are kept too (with and without memory), so the UI can show how many steps memory saved.

Safety: only https URLs on the store's OWN domain are saved or handed back to an agent, so a bad value can never
send an agent to some other website. Reads and writes never raise: a broken memory file just means a normal race.

Stored in a small JSON file (backend/data/product_memory.json, git-ignored). Set PRODUCT_MEMORY=0 to switch it off.
"""

import json
import os
import re
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

from stores import Store

PATH = Path(os.environ.get("MEMORY_PATH") or Path(__file__).parent / "data" / "product_memory.json")


def enabled() -> bool:
    return os.environ.get("PRODUCT_MEMORY", "1") != "0"


def item_key(item: str) -> str:
    """'  Semi Skimmed  Milk 4 pints ' and 'semi skimmed milk 4 pints' are the same item."""
    return re.sub(r"\s+", " ", item.strip().lower())


def valid_url(store: Store, url: str | None) -> bool:
    """True only for an https page on the store's own site."""
    if not url:
        return False
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    domain = store.official_domain
    return parsed.scheme == "https" and bool(domain) and (host == domain or host.endswith("." + domain))


def _load() -> dict:
    try:
        data = json.loads(PATH.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    try:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=PATH.parent, suffix=".tmp")  # write a temp file, then swap it in: no half-written file
        with os.fdopen(fd, "w") as handle:
            json.dump(data, handle, indent=1)
        os.replace(tmp, PATH)
    except OSError:
        pass


def lookup(store: Store, item: str) -> dict | None:
    """The remembered product for this item at this store ({product_name, size, product_url, saved_at}), or None."""
    if not enabled():
        return None
    entry = _load().get("products", {}).get(store.key, {}).get(item_key(item))
    return entry if isinstance(entry, dict) and valid_url(store, entry.get("product_url")) else None


def count_hits(store: Store, items: list[str]) -> int:
    return sum(1 for item in items if lookup(store, item))


def baseline_steps(store_key: str) -> int | None:
    """How many steps this store's last race WITHOUT memory took (what memory is compared against)."""
    if not enabled():
        return None
    value = _load().get("steps", {}).get(store_key, {}).get("without_memory")
    return value if isinstance(value, int) else None


def remember_run(store: Store, run, items: list[str], memory_hits: int) -> int:
    """Save what a finished store run found. Returns how many products were saved. Never raises."""
    if not enabled():
        return 0
    try:
        return _remember_run(store, run, items, memory_hits)
    except Exception:
        return 0


def _remember_run(store: Store, run, items: list[str], memory_hits: int) -> int:
    if run.status != "done" or run.result is None or run.fallback:  # estimates from search results are not saved
        return 0
    data = _load()
    products = data.setdefault("products", {}).setdefault(store.key, {})
    found = run.result.items
    # The agent answers in the order asked. If the counts disagree, match by the text it echoed back instead.
    by_text = {item_key(line.requested): line for line in found}
    saved = 0
    for index, item in enumerate(items):
        line = found[index] if len(found) == len(items) else by_text.get(item_key(item))
        key = item_key(item)
        usable = line is not None and line.in_stock and line.price_gbp is not None and valid_url(store, line.product_url)
        if usable:
            products[key] = {
                "product_name": line.product_name,
                "size": line.size,
                "product_url": line.product_url,  # no price on purpose
                "saved_at": time.time(),
            }
            saved += 1
        else:
            products.pop(key, None)  # missing or out of stock: the old page is no use any more
    steps = data.setdefault("steps", {}).setdefault(store.key, {})
    steps["with_memory" if memory_hits else "without_memory"] = run.steps
    _save(data)
    return saved
