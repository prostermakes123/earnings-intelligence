"""Baseline: the Finance Intelligence 2.0 schema.

Every table that exists at this revision is created by Base.metadata.create_all() in app.db.init_db
(new databases) and the database is then stamped at this revision. Later schema changes must be added
as new revisions (`alembic revision --autogenerate -m "..."`), which init_db applies on startup.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-20
"""

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
