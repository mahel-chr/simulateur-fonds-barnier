"""Client HTTP commun : délai, nouvelles tentatives, cache disque optionnel."""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

import requests

CACHE = Path(os.environ.get("BARNIER_CACHE", Path.home() / ".cache" / "barnier"))
UA = {"User-Agent": "barnier-eligibilite/0.1"}
_session = requests.Session()
_session.headers.update(UA)


def _cle(url: str, params: dict | None) -> Path:
    h = hashlib.sha1((url + json.dumps(params or {}, sort_keys=True)).encode()).hexdigest()
    return CACHE / "http" / h[:2] / h


def get(url: str, params: dict | None = None, *, cache: bool = True, timeout: int = 60,
        essais: int = 3) -> requests.Response:
    for i in range(essais):
        try:
            r = _session.get(url, params=params, timeout=timeout)
            if r.status_code in (429, 502, 503, 504):
                raise requests.HTTPError(f"{r.status_code}")
            return r
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError):
            if i == essais - 1:
                raise
            time.sleep(2 ** i)
    raise RuntimeError("inaccessible")


def get_json(url: str, params: dict | None = None, *, cache: bool = True, ttl_s: int = 7 * 86400):
    p = _cle(url, params)
    if cache and p.exists() and time.time() - p.stat().st_mtime < ttl_s:
        return json.loads(p.read_text())
    r = get(url, params)
    r.raise_for_status()
    data = r.json()
    if cache:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data))
    return data
