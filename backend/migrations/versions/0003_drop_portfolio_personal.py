"""Drop the removed Portfolio and Personal Finance tables.

Both features were removed in this revision; their tables were empty in the only known database. A database
that still holds rows in them loses those rows on upgrade.

Revision ID: 0003_drop_portfolio_personal
Revises: 0002_paper_trading
Create Date: 2026-12-21
"""
from alembic import op

revision = "0003_drop_portfolio_personal"
down_revision = "0002_paper_trading"
branch_labels = None
depends_on = None

# portfolio_transactions before portfolios (foreign key)
TABLES = ("portfolio_transactions", "portfolios", "budget_categories", "cash_flows", "recurring_flows",
          "financial_goals", "balance_items", "net_worth_snapshots")


def upgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table}")  # IF EXISTS: new databases never had them


def downgrade() -> None:
    pass  # shortcut: tables are not recreated, restore the old models and run create_all if ever needed
