"""journey tables: journeys, journey_chapters, chapter_checkins

Revision ID: f3a9b1c7d2e4
Revises: e7b2c4d81f05
Create Date: 2026-12-10 21:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


revision: str = 'f3a9b1c7d2e4'
down_revision: Union[str, Sequence[str], None] = 'e7b2c4d81f05'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('journeys',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('roadmap', sa.JSON(), nullable=False),
    sa.Column('milestone', sa.Integer(), nullable=False),
    sa.Column('next_status', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('made_by', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('created_at', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    sa.Column('updated_at', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_journeys_user_id'), 'journeys', ['user_id'], unique=True)
    op.create_table('journey_chapters',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('milestone', sa.Integer(), nullable=False),
    sa.Column('number', sa.Integer(), nullable=False),
    sa.Column('title', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('goal', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('first_step', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('days', sa.Integer(), nullable=False),
    sa.Column('extra_days', sa.Integer(), nullable=False),
    sa.Column('status', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('refine_status', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('started_on', sa.Date(), nullable=True),
    sa.Column('finished_on', sa.Date(), nullable=True),
    sa.Column('created_at', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_journey_chapters_user_id'), 'journey_chapters', ['user_id'], unique=False)
    op.create_table('chapter_checkins',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('chapter_id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('created_at', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['chapter_id'], ['journey_chapters.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('chapter_id', 'day', name='uq_checkin_chapter_day')
    )
    op.create_index(op.f('ix_chapter_checkins_chapter_id'), 'chapter_checkins', ['chapter_id'], unique=False)
    op.create_index(op.f('ix_chapter_checkins_user_id'), 'chapter_checkins', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_chapter_checkins_user_id'), table_name='chapter_checkins')
    op.drop_index(op.f('ix_chapter_checkins_chapter_id'), table_name='chapter_checkins')
    op.drop_table('chapter_checkins')
    op.drop_index(op.f('ix_journey_chapters_user_id'), table_name='journey_chapters')
    op.drop_table('journey_chapters')
    op.drop_index(op.f('ix_journeys_user_id'), table_name='journeys')
    op.drop_table('journeys')
