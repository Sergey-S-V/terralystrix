"""Bounded repair of server plans when a project screen is requested."""
import time
import threading
from uuid import UUID

_recent={}
_guard=threading.Lock()


def claim(project_id):
    try:UUID(project_id)
    except (ValueError,TypeError,AttributeError):return False
    at=time.monotonic()
    with _guard:
        if at-_recent.get(project_id,-100)<30:return False
        if len(_recent)>256:
            for key in list(_recent):
                if at-_recent[key]>=30:_recent.pop(key)
        _recent[project_id]=at
    return True


def repair(project_id):
    from .preparation import ensure
    ensure(project_id)
