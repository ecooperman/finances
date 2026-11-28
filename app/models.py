"""SQLAlchemy models for the family finances tracker.

Design notes:
- Money is stored as an integer number of cents (`amount_cents`) everywhere,
  never a float - the API layer converts to/from decimal dollars. This keeps
  arithmetic exact and dodges SQLite's float storage entirely.
- Enum-like fields (`direction`, `frequency`, adjustment `kind`) are plain
  String columns validated in the Pydantic layer, not `sa.Enum` - SQLite
  can't ALTER a CHECK/enum constraint in place, so a String keeps the door
  open for adding new values later without a table rebuild.
- `person_id` being NULL means "joint / whole household" rather than
  attributed to one person.
- Every table except `users` belongs to one account (`owner_id`, via
  owned.OwnedMixin): nobody can see or change another person's rows, whatever a
  route asks for (shared_python.owned filters every query and checks every write
  below the routes' own code). Names and references that used to be unique
  across the table (a category name, a provider reference, a month's opening
  balance...) are unique per owner now.
"""

from datetime import datetime

from shared_python import owned
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from .database import Base

# Allowed values for the String "enum" columns - enforced in schemas.py.
DIRECTIONS = ("in", "out")
FREQUENCIES = ("weekly", "biweekly", "monthly", "quarterly", "semiannual", "annual")
# Occurrences per calendar month - the multiplier for the smoothed
# ("per month") figure. Weekly/biweekly are treated as landing every month
# at this smoothed amount (the app doesn't track which weeks fall where).
FREQUENCY_PER_MONTH = {
    "weekly": 52 / 12,
    "biweekly": 26 / 12,
    "monthly": 1.0,
    "quarterly": 1 / 3,
    "semiannual": 1 / 6,
    "annual": 1 / 12,
}
# Months between occurrences - only the sub-monthly cadences restrict which
# calendar months they land in (and so need an anchor_month).
FREQUENCY_INTERVAL_MONTHS = {"quarterly": 3, "semiannual": 6, "annual": 12}
ADJUSTMENT_KINDS = ("add", "remove", "modify")
# How a sinking fund's contribution rate was entered - stored so the form
# round-trips. `annual_amount_cents` is always the derived canonical value.
FUND_ENTRY_UNITS = ("year", "month", "weeks", "months", "times_year")


USER_ACTIVE = "active"
USER_REMOVED = "removed"


class User(Base):
    """A person with an account in this app. Accounts are made only by an administrator (default-deny: signing in is
    not enough) or, for an administrator, on first sign-in. Every other table belongs to one User (owned.OwnedMixin)
    and nobody can see or change another's rows."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String, nullable=False, unique=True)
    status = Column(String, nullable=False, default=USER_ACTIVE, server_default=USER_ACTIVE)
    created_at = Column(DateTime, default=datetime.utcnow)
    # When they last used the app and on how many different (UTC) days: counts only, kept by shared_python.usage for the dashboard's stats pages.
    last_seen_at = Column(DateTime, nullable=True)
    active_days = Column(Integer, nullable=False, default=0, server_default="0")


class Person(Base, owned.OwnedMixin):
    """A label rows can be tagged with (you, a partner, joint...). Just a name and colour to filter by: it is NOT an
    account and gives nobody access to anything. Each account keeps its own list."""

    __tablename__ = "people"
    __table_args__ = (UniqueConstraint("owner_id", "name", name="uq_people_owner_id_name"),)

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)  # unique per account
    color = Column(String, nullable=False, default="#888888")

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Category(Base, owned.OwnedMixin):
    __tablename__ = "categories"
    __table_args__ = (UniqueConstraint("owner_id", "name", name="uq_categories_owner_id_name"),)

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)  # unique per account
    color = Column(String, nullable=False, default="#8a8f98")
    # "dark" or "light" - which text color reads legibly on top of `color`.
    text_color = Column(String, nullable=False, default="dark", server_default="dark")
    sort_order = Column(Integer, nullable=False, default=0)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class RecurringItem(Base, owned.OwnedMixin):
    """A known, repeating cash flow - a salary, the mortgage, HOA dues, a
    quarterly insurance premium. The "knowns" that make up the monthly
    baseline before any one-off activity.
    """

    __tablename__ = "recurring_items"
    __table_args__ = (
        # A provider's reference for a "pay in N months" plan (Affirm calls
        # it a loan id, Klarna an order reference, PayPal something else) -
        # enforcing uniqueness (per account) catches an accidental re-entry. SQLite treats
        # NULLs as distinct, so unset references never collide.
        UniqueConstraint("owner_id", "reference_id", name="uq_recurring_owner_id_reference_id"),
    )

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    amount_cents = Column(Integer, nullable=False)
    direction = Column(String, nullable=False)  # "in" | "out"
    frequency = Column(String, nullable=False, default="monthly")

    # For sub-monthly cadences (quarterly/semi-annual/annual): 1-12, the
    # first calendar month the item lands in; subsequent hits are
    # anchor_month + N * FREQUENCY_INTERVAL_MONTHS[frequency]. Ignored for
    # weekly/biweekly/monthly (which land every month).
    anchor_month = Column(Integer, nullable=True)
    # Purely informational - which day of the month it hits, for display and
    # row ordering. Not used in any math.
    day_of_month = Column(Integer, nullable=True)
    # For weekly/biweekly: 0=Sunday .. 6=Saturday. Lets the Overview calendar
    # place an entry on each occurrence (the amount stays smoothed - each
    # occurrence shows the monthly figure / number of occurrences). No effect
    # on any total.
    day_of_week = Column(Integer, nullable=True)
    # For biweekly: a real date the payment fell on, so the every-14-days
    # phase is known. Optional - without it, biweekly is drawn on every other
    # matching weekday counting from the first one in the month.
    week_anchor = Column(Date, nullable=True)

    category_id = Column(Integer, ForeignKey("categories.id", ondelete="SET NULL"), nullable=True, index=True)
    person_id = Column(Integer, ForeignKey("people.id", ondelete="SET NULL"), nullable=True, index=True)

    active = Column(Boolean, nullable=False, default=True)
    # Monthly money-out items only: instead of landing on one day, the
    # monthly amount is spread across every day of the month as a daily
    # allowance, and the day's real spending can be logged against it
    # (see DailySpend).
    spread_daily = Column(Boolean, nullable=False, default=False, server_default="0")
    # Inclusive "YYYY-MM" bounds; NULL means unbounded on that side.
    start_month = Column(String, nullable=True)
    end_month = Column(String, nullable=True)

    notes = Column(String, nullable=True)
    # Optional provider reference for a "pay in N months" plan
    # (Affirm/Klarna/PayPal). Unique across recurring items - see __table_args__.
    reference_id = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    category = relationship("Category", lazy="joined")
    person = relationship("Person", lazy="joined")


class Transaction(Base, owned.OwnedMixin):
    """A one-off, dated cash flow worth recording - the ad-hoc things that
    "move the needle" (a big purchase, a bonus, a tax refund). Deliberately
    not meant for tracking every $10 coffee.
    """

    __tablename__ = "transactions"
    __table_args__ = (
        # Dedup key for imported rows (see `source`); NULLs (manual entries)
        # don't collide under SQLite's NULL-distinct semantics.
        UniqueConstraint("owner_id", "source", "external_id", name="uq_transaction_owner_source_external"),
    )

    id = Column(Integer, primary_key=True)
    date = Column(Date, nullable=False, index=True)
    description = Column(String, nullable=False)
    amount_cents = Column(Integer, nullable=False)
    direction = Column(String, nullable=False)  # "in" | "out"

    category_id = Column(Integer, ForeignKey("categories.id", ondelete="SET NULL"), nullable=True, index=True)
    person_id = Column(Integer, ForeignKey("people.id", ondelete="SET NULL"), nullable=True, index=True)

    notes = Column(String, nullable=True)

    # Optional: this one-off spend is drawn from a sinking fund. It still
    # counts as real cash flow; it also draws down that fund's balance.
    fund_id = Column(Integer, ForeignKey("funds.id", ondelete="SET NULL"), nullable=True, index=True)

    # Import plumbing - unused by v1 (everything is "manual") but present now
    # so the phase-2 SimpleFIN sync doesn't need a schema migration on these.
    source = Column(String, nullable=False, default="manual")
    external_id = Column(String, nullable=True)
    account_name = Column(String, nullable=True)
    pending = Column(Boolean, nullable=False, default=False)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    category = relationship("Category", lazy="joined")
    person = relationship("Person", lazy="joined")
    fund = relationship("SinkingFund", lazy="joined")


class SinkingFund(Base, owned.OwnedMixin):
    """Money set aside every month for a cost you know is coming but can't
    schedule - vet visits, dog grooming, car repairs, gifts. Contributes
    `annual_amount_cents / 12` to the monthly *provisioning* total (never
    cash flow), and carries a running balance = (accrued since start_month)
    minus (fund-tagged transactions), rolling over across years.
    """

    __tablename__ = "funds"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    # Canonical contribution rate. Monthly set-aside = round(/12).
    annual_amount_cents = Column(Integer, nullable=False)

    # How the user typed the rate, so the form can show it back the same way.
    # entry_unit in FUND_ENTRY_UNITS; entry_period_n is the N for
    # "every N weeks" / "every N months" / "N times per year".
    entry_amount_cents = Column(Integer, nullable=True)
    entry_unit = Column(String, nullable=True)
    entry_period_n = Column(Integer, nullable=True)

    category_id = Column(Integer, ForeignKey("categories.id", ondelete="SET NULL"), nullable=True)
    person_id = Column(Integer, ForeignKey("people.id", ondelete="SET NULL"), nullable=True)

    # "YYYY-MM" - accrual starts here (defaults to the creation month).
    start_month = Column(String, nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    notes = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    category = relationship("Category", lazy="joined")
    person = relationship("Person", lazy="joined")


class TripSettlement(Base, owned.OwnedMixin):
    """Finances' own view of a trip in the trip-planning app. Rows are
    created lazily the first time a trip is excluded, given an override, or
    marked paid. The trip's *cost* is read live from trip-planning (see
    app/services/trips.py) and never stored here.

    `trip_id` is trip-planning's `Trip.id` - a bare int, not an FK (the two
    apps have separate databases).
    """

    __tablename__ = "trip_settlements"
    __table_args__ = (UniqueConstraint("owner_id", "trip_id", name="uq_trip_settlements_owner_id_trip_id"),)

    id = Column(Integer, primary_key=True)
    trip_id = Column(Integer, nullable=False)
    # Hide from the forecast without marking it paid.
    excluded = Column(Boolean, nullable=False, default=False)
    # Use this instead of trip-planning's computed total (flights, etc.).
    override_amount_cents = Column(Integer, nullable=True)
    # Set when "fully paid" - the trip then drops out of the forecast and
    # `settled_transaction_id` points at the one-off cash-flow transaction.
    settled_at = Column(DateTime, nullable=True)
    settled_transaction_id = Column(
        Integer, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    note = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class LinkedList(Base, owned.OwnedMixin):
    """A list in the lists app that has been linked into the budget as one lump-sum planned cost -
    finances' side of it, exactly like TripSettlement is for a trip. The list's cost (what is still to
    buy) is read live from lists and never stored here; this row holds only the choices made here: the
    date it is due (lists have no date of their own, so it is picked when linking), whether it is
    excluded, an override amount, and whether it has been marked fully paid.

    `list_id` is lists' `ItemList.id` - a bare int, not an FK (separate databases). `name` is only the
    last name seen, so a list that has gone missing can still be shown.
    """

    __tablename__ = "linked_lists"
    __table_args__ = (UniqueConstraint("owner_id", "list_id", name="uq_linked_lists_owner_id_list_id"),)

    id = Column(Integer, primary_key=True)
    list_id = Column(Integer, nullable=False)
    name = Column(String, nullable=False)
    due_date = Column(Date, nullable=True)
    excluded = Column(Boolean, nullable=False, default=False)
    override_amount_cents = Column(Integer, nullable=True)
    settled_at = Column(DateTime, nullable=True)
    settled_transaction_id = Column(
        Integer, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    note = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PaymentDeferral(Base, owned.OwnedMixin):
    """A payment that wasn't made in `month` and rolls into the next one.

    One row = "this amount went unpaid in <month>" (a recurring item's
    payment, or a one-off transaction). The next month then shows
    it as a carried-over line (dated the 1st). If that is *also* not paid,
    "carry again" adds a child row (`origin_id` -> the row it continues,
    `month` = the following month) so the debt keeps rolling; a carried line
    with no child row counts as paid in its month. `original_month` is the
    month it was first due. Cash flow only - provisioning ignores deferrals.
    """

    __tablename__ = "payment_deferrals"
    __table_args__ = (
        UniqueConstraint("origin_id", name="uq_payment_deferrals_origin_id"),
        # exactly one of recurring_item_id / transaction_id is set
        CheckConstraint(
            "(recurring_item_id IS NOT NULL) + (transaction_id IS NOT NULL) = 1",
            name="ck_payment_deferrals_one_target",
        ),
    )

    id = Column(Integer, primary_key=True)
    recurring_item_id = Column(
        Integer, ForeignKey("recurring_items.id", ondelete="CASCADE"), nullable=True
    )
    transaction_id = Column(
        Integer, ForeignKey("transactions.id", ondelete="CASCADE"), nullable=True
    )
    month = Column(String, nullable=False)  # "YYYY-MM" it went unpaid in
    original_month = Column(String, nullable=False)  # "YYYY-MM" it was first due
    amount_cents = Column(Integer, nullable=False)
    origin_id = Column(
        Integer, ForeignKey("payment_deferrals.id", ondelete="CASCADE"), nullable=True
    )

    created_at = Column(DateTime, default=datetime.utcnow)


class DailySpend(Base, owned.OwnedMixin):
    """One real cost logged against a daily-spread recurring item on a day
    ("Uber to the airport", $34.20). A day's actual is the sum of its rows;
    a day with none is assumed to cost the planned daily allowance."""

    __tablename__ = "daily_spend"

    id = Column(Integer, primary_key=True)
    recurring_item_id = Column(
        Integer, ForeignKey("recurring_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    date = Column(Date, nullable=False, index=True)
    amount_cents = Column(Integer, nullable=False)
    note = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)


class MonthOpeningBalance(Base, owned.OwnedMixin):
    """A manual override of what a month opens with. Without one, a month
    opens with the previous month's closing balance (see services/balance.py);
    an override replaces that - for when the logged expenses don't add up to
    the real account balance - and the later months roll forward from it."""

    __tablename__ = "month_opening_balances"
    __table_args__ = (UniqueConstraint("owner_id", "month", name="uq_month_opening_balances_owner_id_month"),)

    id = Column(Integer, primary_key=True)
    month = Column(String, nullable=False)  # "YYYY-MM"; one override per month per account
    amount_cents = Column(Integer, nullable=False)  # signed
    note = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AppSetting(Base, owned.OwnedMixin):
    """Tiny key/value store for an account's settings (e.g. the month the
    balance rollover chain starts). One value per key per account."""

    __tablename__ = "app_settings"
    __table_args__ = (UniqueConstraint("owner_id", "key", name="uq_app_settings_owner_id_key"),)

    id = Column(Integer, primary_key=True)
    key = Column(String, nullable=False)
    value = Column(String, nullable=False)


class Scenario(Base, owned.OwnedMixin):
    """A saved "what-if" - a named bundle of adjustments layered over the
    real recurring items at query time. Nothing here ever mutates a
    RecurringItem or Transaction row.
    """

    __tablename__ = "scenarios"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    notes = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    adjustments = relationship(
        "ScenarioAdjustment",
        back_populates="scenario",
        cascade="all, delete-orphan",
        lazy="joined",
    )


class ScenarioAdjustment(Base, owned.OwnedMixin):
    """One tweak within a Scenario. `kind` picks which columns matter:

    - "add":    name, amount_cents, direction, frequency, anchor_month,
                category_id, person_id  (a brand-new hypothetical line);
                or, when add_kind="fund": name, amount_cents (annual),
                category_id, person_id  (a hypothetical sinking fund)
    - "remove": target_recurring_id OR target_fund_id  (pretend it's gone)
    - "modify": (target_recurring_id OR target_fund_id) + exactly one of
                multiplier / override_amount_cents  (scale or replace)

    Recurring/one-off adjustments hit the cash-flow figure; fund adjustments
    hit the provisioning figure only.
    """

    __tablename__ = "scenario_adjustments"

    id = Column(Integer, primary_key=True)
    scenario_id = Column(Integer, ForeignKey("scenarios.id", ondelete="CASCADE"), nullable=False)
    kind = Column(String, nullable=False)  # "add" | "remove" | "modify"
    # For kind="add": "recurring" (default), "fund", "one_time" or "planned" (a list or trip linked
    # into this scenario only: link_kind "list"/"trip" + link_id, `date` = the date it is due, and
    # override_amount_cents an optional lump-sum override - see services/monthly._planned_row).
    add_kind = Column(String, nullable=False, default="recurring", server_default="recurring")

    # --- "add" columns ---
    link_kind = Column(String, nullable=True)  # "list" | "trip", for add_kind="planned"
    link_id = Column(Integer, nullable=True)  # lists' list id / trip-planning's trip id (bare ints)
    name = Column(String, nullable=True)
    amount_cents = Column(Integer, nullable=True)
    direction = Column(String, nullable=True)
    frequency = Column(String, nullable=True, default="monthly")
    anchor_month = Column(Integer, nullable=True)
    # For add_kind="one_time": the day the hypothetical payment lands.
    date = Column(Date, nullable=True)
    category_id = Column(Integer, ForeignKey("categories.id", ondelete="SET NULL"), nullable=True)
    person_id = Column(Integer, ForeignKey("people.id", ondelete="SET NULL"), nullable=True)

    # --- "remove" / "modify" columns ---
    target_recurring_id = Column(
        Integer, ForeignKey("recurring_items.id", ondelete="CASCADE"), nullable=True
    )
    target_fund_id = Column(Integer, ForeignKey("funds.id", ondelete="CASCADE"), nullable=True)
    # a real one-off transaction to remove / modify
    target_transaction_id = Column(
        Integer, ForeignKey("transactions.id", ondelete="CASCADE"), nullable=True
    )
    multiplier = Column(Float, nullable=True)
    override_amount_cents = Column(Integer, nullable=True)

    notes = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    scenario = relationship("Scenario", back_populates="adjustments")
    category = relationship("Category", lazy="joined")
    person = relationship("Person", lazy="joined")
    target_recurring = relationship("RecurringItem", lazy="joined")
    target_fund = relationship("SinkingFund", lazy="joined")
    target_transaction = relationship("Transaction", lazy="joined")


# Tell the dashboard when someone's access to this app changes (shared_python.access_events), so every menu's list of apps follows.
from shared_python import access_events  # noqa: E402

access_events.install(User)
