"""Answer schemas: the exact shape of the data we ask each H agent to return.

H turns these Pydantic models into a JSON Schema and forces the agent's final answer to match it,
so our code reads fields (result.answer.items[0].price_gbp) instead of parsing free text.

Why so many `| None`? If the agent can't find a value (e.g. no Clubcard price), it should say "null"
instead of making one up. It also stops one missing field from failing the whole answer
(H reports that as error_code "answer_validation").
"""

from pydantic import BaseModel, Field


class ItemResult(BaseModel):
    """One line of the shopping list, as found at one store."""

    requested: str = Field(description="The shopping-list line exactly as requested, e.g. 'semi skimmed milk 4 pints'")
    product_name: str | None = Field(default=None, description="Full product name as shown on the store's page")
    size: str | None = Field(default=None, description="Pack size as shown, e.g. '2.272L / 4 pints' or '800g'")
    price_gbp: float | None = Field(
        default=None, description="Standard shelf price in pounds as a number (2.5 not '£2.50'). NOT the loyalty price."
    )
    loyalty_price_gbp: float | None = Field(
        default=None, description="Loyalty member price in pounds (Clubcard / Nectar / Asda Rewards) if shown, else null"
    )
    unit_price: str | None = Field(default=None, description="Unit price text as shown, e.g. '£0.60/litre'")
    in_stock: bool = Field(description="True if the product you report can be bought right now")
    substitute_reason: str | None = Field(
        default=None,
        description="If the reported product is NOT an exact match for the request, why you chose it. Otherwise null",
    )
    product_url: str | None = Field(default=None, description="URL of the product page")


class EgressInfo(BaseModel):
    """What the agent's browser looks like from the outside, read from https://ipinfo.io/json.

    Diagnostic only: it tells us whether the GB proxy is really in use for each session.
    """

    ip: str | None = Field(default=None, description="The 'ip' value from the ipinfo.io page, or null if it did not load")
    country: str | None = Field(default=None, description="The 'country' value, e.g. 'GB', or null if not shown")
    org: str | None = Field(default=None, description="The 'org' value, e.g. 'AS2856 British Telecommunications PLC', or null")


class StoreResult(BaseModel):
    """Everything one store agent returns for the whole shopping list."""

    store: str = Field(description="Store name, e.g. 'Tesco'")
    egress: EgressInfo | None = Field(
        default=None, description="The ip, country and org read from https://ipinfo.io/json before starting. Null if it would not load"
    )
    items: list[ItemResult] = Field(description="One entry per shopping-list line, in the same order as requested")
    delivery_fee_gbp: float | None = Field(
        default=None, description="Delivery fee in pounds ONLY if visible without logging in, otherwise null"
    )
    delivery_note: str | None = Field(
        default=None,
        description="One short sentence on the delivery charge you read, e.g. '£1 to £6 depending on the slot'. Null if none seen",
    )
    small_basket_charge_gbp: float | None = Field(
        default=None,
        description="Extra charge in pounds the site adds to SMALL baskets (a 'minimum basket charge'), if it says so. Else null",
    )
    small_basket_threshold_gbp: float | None = Field(
        default=None, description="The basket value in pounds below which that small-basket charge applies, if stated. Else null"
    )
    minimum_spend_gbp: float | None = Field(
        default=None, description="Minimum basket spend in pounds ONLY if visible without logging in, otherwise null"
    )
    notes: str | None = Field(default=None, description="Anything unusual: blocked by captcha, odd results, etc.")
