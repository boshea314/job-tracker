"""Letters: one row per job's cover letter, tying its posting, angles and versions together

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('letters',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('application_id', sa.Integer(), nullable=True),
    sa.Column('company', sa.String(length=300), nullable=False),
    sa.Column('role', sa.String(length=300), nullable=True),
    sa.Column('posting_text', sa.Text(), nullable=True),
    sa.Column('posting_url', sa.Text(), nullable=True),
    sa.Column('pdf_path', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id']),
    sa.PrimaryKeyConstraint('id')
    )
    for table in ('positionings', 'cover_letters'):
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column('letter_id', sa.Integer(), nullable=True))
            batch.create_index(f'ix_{table}_letter_id', ['letter_id'])
            batch.create_foreign_key(f'fk_{table}_letter_id', 'letters', ['letter_id'], ['id'])


def downgrade() -> None:
    for table in ('cover_letters', 'positionings'):
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(f'fk_{table}_letter_id', type_='foreignkey')
            batch.drop_index(f'ix_{table}_letter_id')
            batch.drop_column('letter_id')
    op.drop_table('letters')
