"""Store config: everything that differs between supermarkets lives here.

To add a store (e.g. Morrisons later), add one entry to STORES. Nothing else needs to change.

NOTE: the search URL patterns are a SHORTCUT for the agent (it skips the homepage and typing in the
search box). Tesco's is verified. Sainsbury's and Asda are from memory and will be confirmed by the first
run. The prompt tells the agent to fall back to the site's own search box if a URL doesn't work.
"""

from dataclasses import dataclass
from urllib.parse import quote


@dataclass(frozen=True)
class Store:
    key: str  # short id used in code, logs and (later) the database
    name: str  # display name
    home_url: str  # where the agent's browser starts
    search_url: str  # search page for one item; {query} is filled in (URL-encoded)
    loyalty_scheme: str  # name of the member-price scheme
    own_brand: str  # name of the store's own brand
    value_range: str  # name of its cheapest own-brand range (counts as own brand for "cheapest")

    def search_url_for(self, item: str) -> str:
        return self.search_url.format(query=quote(item))


STORES: dict[str, Store] = {
    "tesco": Store(
        key="tesco",
        name="Tesco",
        home_url="https://www.tesco.com/groceries/en-GB/",
        search_url="https://www.tesco.com/groceries/en-GB/search?query={query}",
        loyalty_scheme="Clubcard",
        own_brand="Tesco",
        value_range="Everyday Value",
    ),
    "sainsburys": Store(
        key="sainsburys",
        name="Sainsbury's",
        home_url="https://www.sainsburys.co.uk/",
        search_url="https://www.sainsburys.co.uk/gol-ui/SearchResults/{query}",
        loyalty_scheme="Nectar",
        own_brand="Sainsbury's",
        value_range="Basics",
    ),
    "asda": Store(
        key="asda",
        name="Asda",
        home_url="https://groceries.asda.com/",
        search_url="https://groceries.asda.com/search/{query}",
        loyalty_scheme="Asda Rewards",
        own_brand="Asda",
        value_range="Just Essentials",
    ),
}

# The order stores are started in. Add "morrisons" here once concurrency is raised past 3.
DEFAULT_STORES = ["tesco", "sainsburys", "asda"]
