"""Atomic evidence snapshots; collected dates survive provider failures."""
import json
import os
from uuid import uuid4

def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp=path.with_suffix('.'+uuid4().hex+'.pending')
    temp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    os.replace(temp,path)
