"""Baseline: the tables from milestones 1 and 2, before versioning

Revision ID: 0001
Revises: None
"""

import sqlalchemy as sa
from alembic import op

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('applications',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company', sa.String(length=300), nullable=False),
    sa.Column('status', sa.String(length=80), nullable=False),
    sa.Column('role', sa.String(length=300), nullable=True),
    sa.Column('low_salary', sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column('high_salary', sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column('date_submitted', sa.Date(), nullable=True),
    sa.Column('link', sa.Text(), nullable=True),
    sa.Column('rejection_reason', sa.String(length=80), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('salary_period', sa.String(length=8), nullable=True),
    sa.Column('clean_link', sa.Text(), nullable=True),
    sa.Column('job_key', sa.Text(), nullable=True),
    sa.Column('import_key', sa.String(length=64), nullable=True),
    sa.Column('sheet_row', sa.Integer(), nullable=True),
    sa.Column('missing_from_sheet', sa.Boolean(), nullable=False),
    sa.Column('edited_in_app', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('import_key')
    )
    with op.batch_alter_table('applications', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_applications_date_submitted'), ['date_submitted'], unique=False)
        batch_op.create_index(batch_op.f('ix_applications_job_key'), ['job_key'], unique=False)
        batch_op.create_index(batch_op.f('ix_applications_status'), ['status'], unique=False)

    op.create_table('overnight_queue',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('link', sa.Text(), nullable=False),
    sa.Column('type', sa.String(length=40), nullable=True),
    sa.Column('status', sa.String(length=40), nullable=True),
    sa.Column('company', sa.String(length=300), nullable=True),
    sa.Column('role', sa.String(length=300), nullable=True),
    sa.Column('date_filled', sa.Date(), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('clean_link', sa.Text(), nullable=True),
    sa.Column('job_key', sa.Text(), nullable=True),
    sa.Column('import_key', sa.String(length=64), nullable=True),
    sa.Column('sheet_row', sa.Integer(), nullable=True),
    sa.Column('missing_from_sheet', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('import_key')
    )
    with op.batch_alter_table('overnight_queue', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_overnight_queue_job_key'), ['job_key'], unique=False)
        batch_op.create_index(batch_op.f('ix_overnight_queue_status'), ['status'], unique=False)

    op.create_table('settings',
    sa.Column('key', sa.String(length=60), nullable=False),
    sa.Column('value', sa.Text(), nullable=False),
    sa.PrimaryKeyConstraint('key')
    )

    op.create_table('form_runs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('queue_item_id', sa.Integer(), nullable=False),
    sa.Column('site', sa.String(length=40), nullable=True),
    sa.Column('outcome', sa.String(length=40), nullable=False),
    sa.Column('fields_json', sa.Text(), nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['queue_item_id'], ['overnight_queue.id'], ),
    sa.PrimaryKeyConstraint('id')
    )

    op.create_table('positionings',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('application_id', sa.Integer(), nullable=True),
    sa.Column('queue_item_id', sa.Integer(), nullable=True),
    sa.Column('posting_text', sa.Text(), nullable=True),
    sa.Column('angle_markdown', sa.Text(), nullable=False),
    sa.Column('details_json', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ),
    sa.ForeignKeyConstraint(['queue_item_id'], ['overnight_queue.id'], ),
    sa.PrimaryKeyConstraint('id')
    )

    op.create_table('status_history',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('application_id', sa.Integer(), nullable=False),
    sa.Column('old_status', sa.String(length=80), nullable=True),
    sa.Column('new_status', sa.String(length=80), nullable=False),
    sa.Column('changed_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('status_history', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_status_history_application_id'), ['application_id'], unique=False)

    op.create_table('cover_letters',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('application_id', sa.Integer(), nullable=True),
    sa.Column('queue_item_id', sa.Integer(), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('positioning_id', sa.Integer(), nullable=True),
    sa.Column('salutation', sa.String(length=200), nullable=True),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('fact_ids', sa.Text(), nullable=True),
    sa.Column('confirm_json', sa.Text(), nullable=True),
    sa.Column('revision_note', sa.Text(), nullable=True),
    sa.Column('approved', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ),
    sa.ForeignKeyConstraint(['positioning_id'], ['positionings.id'], ),
    sa.ForeignKeyConstraint(['queue_item_id'], ['overnight_queue.id'], ),
    sa.PrimaryKeyConstraint('id')
    )

    # The sheet's "Tracking Template" columns, names and order.
    op.execute(sa.text("""
        CREATE VIEW tracking_template AS
        SELECT company AS "Column 1", status AS "Application Status", role AS "Role",
               low_salary AS "Low Salary", high_salary AS "High Salary",
               date_submitted AS "Date Submitted", link AS "Link to Job Req",
               rejection_reason AS "Rejection Reason", notes AS "Notes/Contact"
        FROM applications WHERE NOT missing_from_sheet
    """))


def downgrade() -> None:
    op.execute(sa.text("DROP VIEW tracking_template"))
    op.drop_table('cover_letters')
    op.drop_table('status_history')
    op.drop_table('positionings')
    op.drop_table('form_runs')
    op.drop_table('settings')
    op.drop_table('overnight_queue')
    op.drop_table('applications')
