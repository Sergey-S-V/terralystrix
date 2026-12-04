"""Durable local notifications, decision snapshots and premises observations."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='0008'
down_revision='0007'
def upgrade():
    for table in ('decision_scenario','premises_observation'):
        op.create_table(table,sa.Column('id',sa.String(36),primary_key=True),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),sa.Column('project_id',sa.String(36),sa.ForeignKey('project.id'),nullable=False),sa.Column('payload',JSONB(),nullable=False))
        op.create_index('ix_'+table+'_project_id',table,['project_id'])
    op.create_table('local_notification',sa.Column('id',sa.String(36),primary_key=True),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),sa.Column('project_id',sa.String(36),sa.ForeignKey('project.id'),nullable=True),sa.Column('event_key',sa.String(200),nullable=False,unique=True),sa.Column('payload',JSONB(),nullable=False),sa.Column('read_at',sa.DateTime(timezone=True),nullable=True))
    op.create_index('ix_local_notification_project_id','local_notification',['project_id'])
def downgrade():
    for table in ('local_notification','premises_observation','decision_scenario'):op.drop_table(table)
