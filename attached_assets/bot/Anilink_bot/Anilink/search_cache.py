"""Thread-safe in-memory cache for search results and AniSkip data."""
import time
import threading

_lock = threading.Lock()
_cache: dict = {}
TTL = 300  # 5 minutes

_aniskip_lock = threading.Lock()
_aniskip_cache: dict = {}
ANISKIP_TTL = 86400  # 24 hours


def get(key: str):
    with _lock:
        entry = _cache.get(key)
    if entry and time.time() - entry["ts"] < TTL:
        return entry["data"]
    return None


def set(key: str, data):
    with _lock:
        _cache[key] = {"data": data, "ts": time.time()}


def clear_old():
    now = time.time()
    with _lock:
        stale = [k for k, v in _cache.items() if now - v["ts"] >= TTL]
        for k in stale:
            del _cache[k]


def get_aniskip_cache(key: str):
    with _aniskip_lock:
        entry = _aniskip_cache.get(key)
    if entry and time.time() - entry["ts"] < ANISKIP_TTL:
        return entry["data"]
    return None


def set_aniskip_cache(key: str, data):
    with _aniskip_lock:
        _aniskip_cache[key] = {"data": data, "ts": time.time()}


def clear_aniskip_cache():
    with _aniskip_lock:
        _aniskip_cache.clear()
