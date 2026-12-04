from contextlib import contextmanager
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import settings

class Base(DeclarativeBase):
    pass

engine = create_engine(settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=2,hide_parameters=True)
Session = sessionmaker(engine, expire_on_commit=False)

@contextmanager
def transaction():
    with Session() as session:
        with session.begin():
            session.execute(text('SELECT pg_advisory_xact_lock_shared(1001)'))
            yield session

def get_session():
    with Session() as session:
        yield session

@contextmanager
def read_snapshot():
    """Consistent analytics inputs without holding the mutable job row lock."""
    with Session(bind=engine.execution_options(isolation_level='REPEATABLE READ')) as session:
        with session.begin():
            session.execute(text('SET TRANSACTION READ ONLY'))
            yield session
