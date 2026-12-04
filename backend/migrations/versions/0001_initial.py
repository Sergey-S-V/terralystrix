"""Initial versioned application schema. Procrastinate manages its own schema."""
from alembic import op
from app.db import Base
from app import models
revision = '0001'
down_revision = None

def upgrade():
    op.execute('CREATE EXTENSION IF NOT EXISTS postgis')
    from pathlib import Path
    op.execute(Path(__file__).with_name('0001_schema.sql').read_text(encoding='utf-8'))

def downgrade():
    Base.metadata.drop_all(op.get_bind())
