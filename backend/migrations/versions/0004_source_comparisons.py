"""Persist source comparisons independently of mutable canonical fields."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='0004'
down_revision='0003'

def upgrade():
 op.create_table('source_comparison',sa.Column('id',sa.String(36),primary_key=True),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),sa.Column('project_id',sa.String(36),sa.ForeignKey('project.id'),nullable=False),sa.Column('manifest',JSONB(),nullable=False),sa.Column('result',JSONB(),nullable=False))
 op.create_index('ix_source_comparison_project_id','source_comparison',['project_id'])

def downgrade():op.drop_table('source_comparison')
