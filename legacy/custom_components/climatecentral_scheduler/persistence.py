"""Atomic JSON persistence with surfaced write failures (runs in HA executor)."""
import json
import os
from pathlib import Path
import tempfile


def load(path):
    try:
        raw=json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    if not isinstance(raw,dict) or raw.get('version')!=1 or not isinstance(raw.get('data'),dict):
        raise ValueError('Unknown scheduler storage format; original preserved')
    return raw['data']


def save(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    payload=json.dumps({'version':1,'data':data},allow_nan=False,ensure_ascii=False,separators=(',',':'))
    fd,temp=tempfile.mkstemp(prefix=path.name+'.',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as stream:
            stream.write(payload);stream.flush();os.fsync(stream.fileno())
        os.replace(temp,path)
        directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try: os.fsync(directory)
        finally: os.close(directory)
    finally:
        if os.path.exists(temp): os.unlink(temp)
