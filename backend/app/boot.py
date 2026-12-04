import os,subprocess,sys
os.umask(0o002)
from .db import engine
from .installation import verify
with engine.begin() as connection:verify(connection,claim=True)
from .shared_storage import prepare as prepare_shared_storage
prepare_shared_storage()
subprocess.run([sys.executable,'-m','alembic','upgrade','head'],check=True)
subprocess.run([sys.executable,'-m','app.migrate'],check=True)
with engine.begin() as connection:verify(connection,claim=True)
os.execvp('uvicorn',['uvicorn','app.main:app','--host','0.0.0.0','--port','8000','--proxy-headers'])
