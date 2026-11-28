"""indexes on the columns the app looks rows up by (foreign keys and a date), so a lookup no longer reads the whole table

Revision ID: p5e6f7a8b9c0
Revises: h5d9e2f6b0c4
"""
from typing import Sequence, Union

from alembic import op

revision: str = "p5e6f7a8b9c0"
down_revision: Union[str, Sequence[str], None] = "h5d9e2f6b0c4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_transactions_category_id", "transactions", ["category_id"])
    op.create_index("ix_transactions_person_id", "transactions", ["person_id"])
    op.create_index("ix_transactions_fund_id", "transactions", ["fund_id"])
    op.create_index("ix_transactions_date", "transactions", ["date"])
    op.create_index("ix_recurring_items_category_id", "recurring_items", ["category_id"])
    op.create_index("ix_recurring_items_person_id", "recurring_items", ["person_id"])


def downgrade() -> None:
    op.drop_index("ix_recurring_items_person_id", table_name="recurring_items")
    op.drop_index("ix_recurring_items_category_id", table_name="recurring_items")
    op.drop_index("ix_transactions_date", table_name="transactions")
    op.drop_index("ix_transactions_fund_id", table_name="transactions")
    op.drop_index("ix_transactions_person_id", table_name="transactions")
    op.drop_index("ix_transactions_category_id", table_name="transactions")
