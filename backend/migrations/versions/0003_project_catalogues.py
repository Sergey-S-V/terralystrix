"""Keep a project's canonical representation tied to its own data versions."""
from alembic import op
import sqlalchemy as sa
revision='0003'
down_revision='0002'
def upgrade():
    bind=op.get_bind()
    shared=bind.scalar(sa.text('SELECT count(*) FROM (SELECT pl.place_id FROM place_link pl JOIN dataset_version dv ON dv.id=pl.dataset_id GROUP BY pl.place_id HAVING count(DISTINCT dv.project_id)>1) x'))
    if shared: raise RuntimeError('Shared legacy canonical places require an explicit preserving split before migration 0003')
    op.add_column('canonical_place',sa.Column('project_id',sa.String(36),nullable=True))
    op.execute("UPDATE canonical_place cp SET project_id=(SELECT dv.project_id FROM source_observation o JOIN dataset_version dv ON dv.id=o.dataset_id WHERE cp.source_key=o.source_id || ':' || o.external_id ORDER BY dv.created_at LIMIT 1)")
    missing=bind.scalar(sa.text('SELECT count(*) FROM canonical_place WHERE project_id IS NULL'))
    if missing: raise RuntimeError('Legacy canonical place has no source observation; ownership must be resolved')
    op.execute("UPDATE canonical_place SET source_key=split_part(source_key,':',1)||':'||project_id||':'||substring(source_key FROM position(':' IN source_key)+1)")
    op.alter_column('canonical_place','project_id',nullable=False)
    op.create_foreign_key('fk_place_project','canonical_place','project',['project_id'],['id'])
    op.create_index('ix_canonical_place_project_id','canonical_place',['project_id'])
def downgrade():
    raise RuntimeError('Restore the pre-migration backup into a separate database; do not collapse project catalogues')
