"""Form runs: start from a tracker job or the queue, link the letter, record submission

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('form_runs') as batch:
        batch.alter_column('queue_item_id', existing_type=sa.Integer(), nullable=True)
        batch.add_column(sa.Column('application_id', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('letter_id', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('url', sa.Text(), nullable=True))
        batch.add_column(sa.Column('submitted_at', sa.DateTime(), nullable=True))
        batch.create_index('ix_form_runs_application_id', ['application_id'])
        batch.create_foreign_key('fk_form_runs_application_id', 'applications',
                                 ['application_id'], ['id'])
        batch.create_foreign_key('fk_form_runs_letter_id', 'letters', ['letter_id'], ['id'])


def downgrade() -> None:
    with op.batch_alter_table('form_runs') as batch:
        batch.drop_constraint('fk_form_runs_letter_id', type_='foreignkey')
        batch.drop_constraint('fk_form_runs_application_id', type_='foreignkey')
        batch.drop_index('ix_form_runs_application_id')
        batch.drop_column('submitted_at')
        batch.drop_column('url')
        batch.drop_column('letter_id')
        batch.drop_column('application_id')
        batch.alter_column('queue_item_id', existing_type=sa.Integer(), nullable=False)
