"""Store immutable directed routing matrices."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='0005'
down_revision='0004'
def upgrade():
 op.create_table('route_matrix',sa.Column('id',sa.String(36),primary_key=True),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),sa.Column('project_id',sa.String(36),sa.ForeignKey('project.id'),nullable=False),sa.Column('manifest',JSONB(),nullable=False),sa.Column('result',JSONB(),nullable=False))
 op.create_index('ix_route_matrix_project_id','route_matrix',['project_id'])
def downgrade():op.drop_table('route_matrix')
