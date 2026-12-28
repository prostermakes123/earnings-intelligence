"""Live tracking of quant-model forecasts.

Revision ID: 0005_quant_predictions
Revises: 0004_multi_agent_options
Create Date: 2026-12-28
"""
import sqlalchemy as sa
from alembic import op

revision = "0005_quant_predictions"
down_revision = "0004_multi_agent_options"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "paper_quant_predictions" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "paper_quant_predictions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("as_of", sa.Date(), nullable=False, index=True),
        sa.Column("ticker", sa.String(32), nullable=False),
        sa.Column("p", sa.Float(), nullable=False),
        sa.Column("p_market", sa.Float()),
        sa.Column("p_selection", sa.Float()),
        sa.Column("model_trained_at", sa.String(40)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("fwd_return", sa.Float()),
        sa.Column("resolved_on", sa.Date()),
        sa.UniqueConstraint("as_of", "ticker", name="uq_quant_prediction"),
    )


def downgrade() -> None:
    op.drop_table("paper_quant_predictions")
