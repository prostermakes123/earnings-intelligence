"""Several paper agents, and long option positions.

Existing accounts and the existing agent row become agent #1, so the original agent is unchanged.
Ticker columns widen to 32 characters for OCC option symbols (SQLite ignores VARCHAR lengths, so only other
databases are altered).

Revision ID: 0004_multi_agent_options
Revises: 0003_drop_portfolio_personal
Create Date: 2026-12-28
"""
import sqlalchemy as sa
from alembic import op

revision = "0004_multi_agent_options"
down_revision = "0003_drop_portfolio_personal"
branch_labels = None
depends_on = None

TICKER_TABLES = ("paper_positions", "paper_orders", "paper_trades", "paper_trade_decisions", "paper_agent_logs", "paper_risk_events")


def _cols(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "paper_trading_accounts" not in tables:
        return  # a new database: create_all builds the current tables
    adds = {
        "paper_trading_accounts": [sa.Column("agent_id", sa.Integer(), nullable=False, server_default="1")],
        "paper_agent_settings": [sa.Column("name", sa.String(120), nullable=False, server_default="AI Paper Trading Agent"),
                                 sa.Column("profile", sa.String(20), nullable=False, server_default="standard")],
        "paper_positions": [sa.Column("asset_type", sa.String(8), nullable=False, server_default="stock"),
                            sa.Column("underlying", sa.String(16), nullable=True), sa.Column("option_right", sa.String(4), nullable=True),
                            sa.Column("strike", sa.Numeric(20, 6), nullable=True), sa.Column("expiry", sa.Date(), nullable=True)],
    }
    for table, cols in adds.items():
        have = _cols(table)
        for col in cols:
            if col.name not in have:
                op.add_column(table, col)
    if "ix_paper_trading_accounts_agent_id" not in {i["name"] for i in sa.inspect(op.get_bind()).get_indexes("paper_trading_accounts")}:
        op.create_index("ix_paper_trading_accounts_agent_id", "paper_trading_accounts", ["agent_id"])
    if op.get_bind().dialect.name != "sqlite":
        for table in TICKER_TABLES:
            op.alter_column(table, "ticker", type_=sa.String(32))


def downgrade() -> None:
    pass  # shortcut: columns are additive and harmless to older code; drop them by hand if ever needed
