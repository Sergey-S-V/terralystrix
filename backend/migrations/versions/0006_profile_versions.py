"""Immutable business profiles and weight sensitivity scenarios."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='0006'
down_revision='0005'
def upgrade():
    op.create_table('profile_version',sa.Column('id',sa.String(36),primary_key=True),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),sa.Column('profile_id',sa.String(36),nullable=False),sa.Column('project_id',sa.String(36),sa.ForeignKey('project.id'),nullable=False),sa.Column('version',sa.Integer(),nullable=False),sa.Column('name',sa.String(200),nullable=False),sa.Column('configuration',JSONB(),nullable=False),sa.UniqueConstraint('profile_id','version'))
    for column in ('profile_id','project_id'):op.create_index('ix_profile_version_'+column,'profile_version',[column])
    op.create_table('weight_scenario',sa.Column('id',sa.String(36),primary_key=True),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),sa.Column('analysis_id',sa.String(36),sa.ForeignKey('analysis_run.id'),nullable=False),sa.Column('manifest',JSONB(),nullable=False),sa.Column('result',JSONB(),nullable=False))
    op.create_index('ix_weight_scenario_analysis_id','weight_scenario',['analysis_id'])
def downgrade():
    op.drop_table('weight_scenario');op.drop_table('profile_version')
