from sqlalchemy import text
from .db import engine
from .jobs import queue
with engine.connect() as connection:
    present=connection.scalar(text("SELECT to_regclass('procrastinate_jobs')"))
if not present:
    with queue.open(): queue.schema_manager.apply_schema()
