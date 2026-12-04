from pathlib import Path
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str = 'postgresql+psycopg://bestplaces:local@db/bestplaces'
    data_dir: Path = Path('/data')
    database_storage: str = 'bestplaces_pgdata Docker volume'
    max_upload_bytes: int = 10 * 1024 * 1024
    max_import_rows: int = 10000
    allow_domains: str = 'overpass-api.de,vkusvill.ru'
    routing_graph_dir: str = 'published/routing'
    preparation_concurrency: int = 4

settings = Settings()
for folder in ('raw','staging','published','reports','routing'):
    (settings.data_dir/folder).mkdir(parents=True, exist_ok=True)
