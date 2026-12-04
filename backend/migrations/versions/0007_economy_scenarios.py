"""Immutable arithmetic economy assumptions and results."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='0007'
down_revision='0006'
def upgrade():
    op.create_table('economy_scenario',sa.Column('id',sa.String(36),primary_key=True),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),sa.Column('analysis_id',sa.String(36),sa.ForeignKey('analysis_run.id'),nullable=False),sa.Column('manifest',JSONB(),nullable=False),sa.Column('result',JSONB(),nullable=False))
    op.create_index('ix_economy_scenario_analysis_id','economy_scenario',['analysis_id'])
def downgrade():op.drop_table('economy_scenario')
