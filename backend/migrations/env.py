"""Alembic environment: uses the app's engine and metadata, so DATABASE_URL drives migrations."""
from alembic import context

from app.db import Base, engine
from app import fin_models, models, providers  # noqa: F401  (register every table)
from app.routers import news  # noqa: F401
from app.paper_trading import models as paper_models  # noqa: F401

target_metadata = Base.metadata

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=connection.dialect.name == "sqlite")
    with context.begin_transaction():
        context.run_migrations()
