"""Alembic environment. The connection is always passed in by jobapp.schema."""

from alembic import context

from jobapp.models import Base

connection = context.config.attributes["connection"]
context.configure(connection=connection, target_metadata=Base.metadata,
                  render_as_batch=True, compare_type=True)
with context.begin_transaction():
    context.run_migrations()
