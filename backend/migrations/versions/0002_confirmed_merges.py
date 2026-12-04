"""Explicit reversible user-confirmed deduplication; no brand-only automatic merge."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='0002'
down_revision='0001'
def upgrade():
    op.create_table('place_merge',sa.Column('id',sa.String(36),primary_key=True),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),sa.Column('primary_id',sa.String(36),sa.ForeignKey('canonical_place.id'),nullable=False),sa.Column('secondary_id',sa.String(36),sa.ForeignKey('canonical_place.id'),nullable=False,unique=True),sa.Column('active',sa.Boolean(),nullable=False),sa.Column('audit',JSONB(),nullable=False))
def downgrade(): op.drop_table('place_merge')
