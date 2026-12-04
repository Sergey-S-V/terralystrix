"""Create local Docker settings without overwriting an existing installation."""
import os
import secrets
from pathlib import Path


def create(root: Path):
    root=root.resolve()
    path=root/'.env'
    values={
        'POSTGRES_PASSWORD':secrets.token_hex(32),
        'WEB_PORT':'8080',
        'BESTPLACES_INSTANCE_NAME':'terralystrix',
        'BESTPLACES_WORKSPACE':root.as_posix(),
        'DATA_PATH':'./data',
        'DB_VOLUME_NAME':'terralystrix_pgdata',
    }
    descriptor=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(descriptor,'w',encoding='utf-8',newline='\n') as output:
        output.write(''.join(f'{key}={value}\n' for key,value in values.items()))
    return path


if __name__=='__main__':
    try:create(Path(__file__).resolve().parents[1])
    except FileExistsError:raise SystemExit('Existing .env preserved. Edit local settings there if necessary.')
    print('Local .env created with a random database password. No secrets printed.')
