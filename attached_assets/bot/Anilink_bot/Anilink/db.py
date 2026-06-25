import sqlite3
import json
import threading
import time
from config import DB_PATH

# =====================================================
# Thread-local connection pool
# =====================================================

_local = threading.local()

def get_connection() -> sqlite3.Connection:
    con = getattr(_local, "con", None)
    if con is None:
        con = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        con.execute("PRAGMA cache_size=-32000")
        con.execute("PRAGMA temp_store=MEMORY")
        _local.con = con
    return con


def _json(value):
    return json.dumps(value, ensure_ascii=False)


# =====================================================
# In-memory session cache
# =====================================================

_SESSION_CACHE: dict[int, tuple[dict, float]] = {}
_SESSION_CACHE_TTL = 120
_SESSION_LOCK = threading.Lock()


def _session_cache_get(user_id: int):
    with _SESSION_LOCK:
        entry = _SESSION_CACHE.get(user_id)
    if entry and time.time() - entry[1] < _SESSION_CACHE_TTL:
        return entry[0]
    return None


def _session_cache_set(user_id: int, data: dict):
    with _SESSION_LOCK:
        _SESSION_CACHE[user_id] = (data, time.time())


def _session_cache_delete(user_id: int):
    with _SESSION_LOCK:
        _SESSION_CACHE.pop(user_id, None)


# =====================================================
# DB init
# =====================================================

def init_db():
    con = get_connection()
    cur = con.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS watched (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            shikimori_id TEXT NOT NULL,
            title TEXT NOT NULL,
            genres TEXT NOT NULL DEFAULT '[]',
            rating REAL DEFAULT NULL,
            watched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            user_id INTEGER PRIMARY KEY,
            data TEXT NOT NULL DEFAULT '{}'
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS video_cache (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shikimori_id TEXT NOT NULL,
            translation_id TEXT NOT NULL,
            episode INTEGER NOT NULL,
            quality INTEGER NOT NULL,
            owner_id INTEGER NOT NULL,
            video_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(shikimori_id, translation_id, episode, quality)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS upload_locks (
            cache_key TEXT PRIMARY KEY,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS favorites (
            user_id INTEGER NOT NULL,
            shikimori_id TEXT NOT NULL,
            title TEXT NOT NULL,
            poster_url TEXT DEFAULT '',
            genres TEXT NOT NULL DEFAULT '[]',
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, shikimori_id)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS continue_watching (
            user_id INTEGER NOT NULL,
            shikimori_id TEXT NOT NULL,
            title TEXT NOT NULL,
            poster_url TEXT DEFAULT '',
            genres TEXT NOT NULL DEFAULT '[]',
            voice_label TEXT DEFAULT '',
            translation_id TEXT NOT NULL DEFAULT '0',
            quality INTEGER NOT NULL DEFAULT 720,
            last_episode INTEGER NOT NULL DEFAULT 1,
            total_episodes INTEGER NOT NULL DEFAULT 0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, shikimori_id)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS admins (
            user_id INTEGER PRIMARY KEY,
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS download_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            episode INTEGER NOT NULL DEFAULT 0,
            quality INTEGER NOT NULL DEFAULT 720,
            file_size_mb REAL NOT NULL DEFAULT 0,
            duration_sec REAL NOT NULL DEFAULT 0,
            speed_mbps REAL NOT NULL DEFAULT 0,
            from_cache INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ── Подписки на тайтлы (уведомления о новых сериях) ──────────
    cur.execute("""
        CREATE TABLE IF NOT EXISTS anime_subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            shikimori_id TEXT NOT NULL,
            title TEXT NOT NULL,
            translation_id TEXT NOT NULL DEFAULT '0',
            voice_label TEXT NOT NULL DEFAULT '',
            poster_url TEXT NOT NULL DEFAULT '',
            last_known_episode INTEGER NOT NULL DEFAULT 0,
            quality INTEGER NOT NULL DEFAULT 720,
            paused INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, shikimori_id, translation_id)
        )
    """)

    # ── Лог уведомлений ──────────────────────────────────────────
    cur.execute("""
        CREATE TABLE IF NOT EXISTS notification_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            shikimori_id TEXT NOT NULL,
            episode INTEGER NOT NULL,
            sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Indexes
    cur.execute("CREATE INDEX IF NOT EXISTS idx_watched_user ON watched(user_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_favorites_user ON favorites(user_id, added_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_continue_user ON continue_watching(user_id, updated_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_video_cache ON video_cache(shikimori_id, translation_id, episode, quality)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_stats_created ON download_stats(created_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_subs_user ON anime_subscriptions(user_id)")

    cur.execute("DELETE FROM upload_locks")
    con.commit()


# =====================================================
# Sessions
# =====================================================

def set_session(user_id: int, data: dict):
    _session_cache_set(user_id, data)
    con = get_connection()
    con.execute(
        "INSERT OR REPLACE INTO sessions (user_id, data) VALUES (?, ?)",
        (user_id, _json(data))
    )
    con.commit()


def get_session(user_id: int) -> dict:
    cached = _session_cache_get(user_id)
    if cached is not None:
        return cached
    con = get_connection()
    cur = con.execute("SELECT data FROM sessions WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    if not row:
        return {}
    try:
        data = json.loads(row["data"])
    except Exception:
        data = {}
    _session_cache_set(user_id, data)
    return data


def clear_session(user_id: int):
    _session_cache_delete(user_id)
    con = get_connection()
    con.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
    con.commit()


# =====================================================
# Watched
# =====================================================

def add_watched(user_id: int, shikimori_id: str, title: str, genres: list):
    con = get_connection()
    cur = con.execute(
        "SELECT id FROM watched WHERE user_id=? AND shikimori_id=?",
        (user_id, shikimori_id)
    )
    if not cur.fetchone():
        con.execute(
            "INSERT INTO watched (user_id, shikimori_id, title, genres) VALUES (?, ?, ?, ?)",
            (user_id, shikimori_id, title, _json(genres))
        )
        con.commit()


def set_rating(user_id: int, shikimori_id: str, rating: float):
    con = get_connection()
    con.execute(
        "UPDATE watched SET rating=? WHERE user_id=? AND shikimori_id=?",
        (rating, user_id, shikimori_id)
    )
    con.commit()


def get_watched(user_id: int):
    con = get_connection()
    cur = con.execute(
        "SELECT shikimori_id, title, genres, rating, watched_at FROM watched WHERE user_id=? ORDER BY watched_at DESC",
        (user_id,)
    )
    rows = cur.fetchall()
    result = []
    for row in rows:
        try:
            genres = json.loads(row["genres"]) if row["genres"] else []
        except Exception:
            genres = []
        result.append({
            "shikimori_id": row["shikimori_id"],
            "title": row["title"],
            "genres": genres,
            "rating": row["rating"],
            "watched_at": row["watched_at"],
        })
    return result


# =====================================================
# Favorites
# =====================================================

def add_favorite(user_id: int, shikimori_id: str, title: str,
                 poster_url: str = "", genres: list | None = None):
    con = get_connection()
    con.execute(
        """
        INSERT OR REPLACE INTO favorites
            (user_id, shikimori_id, title, poster_url, genres, added_at)
        VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """,
        (user_id, shikimori_id, title, poster_url or "", _json(genres or []))
    )
    con.commit()


def remove_favorite(user_id: int, shikimori_id: str):
    con = get_connection()
    con.execute("DELETE FROM favorites WHERE user_id=? AND shikimori_id=?", (user_id, shikimori_id))
    con.commit()


def toggle_favorite(user_id: int, shikimori_id: str, title: str,
                    poster_url: str = "", genres: list | None = None) -> bool:
    if is_favorite(user_id, shikimori_id):
        remove_favorite(user_id, shikimori_id)
        return False
    add_favorite(user_id, shikimori_id, title, poster_url=poster_url, genres=genres)
    return True


def is_favorite(user_id: int, shikimori_id: str) -> bool:
    con = get_connection()
    cur = con.execute("SELECT 1 FROM favorites WHERE user_id=? AND shikimori_id=?", (user_id, shikimori_id))
    return cur.fetchone() is not None


def get_favorites(user_id: int, limit: int = 50):
    con = get_connection()
    cur = con.execute(
        """
        SELECT shikimori_id, title, poster_url, genres, added_at
        FROM favorites WHERE user_id=?
        ORDER BY added_at DESC LIMIT ?
        """,
        (user_id, limit)
    )
    result = []
    for row in cur.fetchall():
        try:
            genres = json.loads(row["genres"]) if row["genres"] else []
        except Exception:
            genres = []
        result.append({
            "shikimori_id": row["shikimori_id"],
            "title": row["title"],
            "poster_url": row["poster_url"] or "",
            "genres": genres,
            "image": row["poster_url"] or "",
        })
    return result


# =====================================================
# Continue watching
# =====================================================

def save_progress(
    user_id: int, shikimori_id: str, title: str, last_episode: int,
    translation_id: str = "0", quality: int = 720, total_episodes: int = 0,
    genres: list | None = None, voice_label: str = "", poster_url: str = "",
):
    con = get_connection()
    con.execute(
        """
        INSERT INTO continue_watching
            (user_id, shikimori_id, title, poster_url, genres, voice_label,
             translation_id, quality, last_episode, total_episodes, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(user_id, shikimori_id) DO UPDATE SET
            title=excluded.title, poster_url=excluded.poster_url,
            genres=excluded.genres, voice_label=excluded.voice_label,
            translation_id=excluded.translation_id, quality=excluded.quality,
            last_episode=excluded.last_episode, total_episodes=excluded.total_episodes,
            updated_at=CURRENT_TIMESTAMP
        """,
        (
            user_id, shikimori_id, title, poster_url or "",
            _json(genres or []), voice_label or "",
            str(translation_id or "0"), int(quality or 720),
            int(last_episode or 1), int(total_episodes or 0),
        )
    )
    con.commit()


def remove_progress(user_id: int, shikimori_id: str):
    con = get_connection()
    con.execute("DELETE FROM continue_watching WHERE user_id=? AND shikimori_id=?", (user_id, shikimori_id))
    con.commit()


def get_continue_watching(user_id: int, limit: int = 20):
    con = get_connection()
    cur = con.execute(
        """
        SELECT shikimori_id, title, poster_url, genres, voice_label,
               translation_id, quality, last_episode, total_episodes, updated_at
        FROM continue_watching WHERE user_id=?
        ORDER BY updated_at DESC LIMIT ?
        """,
        (user_id, limit)
    )
    result = []
    for row in cur.fetchall():
        try:
            genres = json.loads(row["genres"]) if row["genres"] else []
        except Exception:
            genres = []
        next_ep = int(row["last_episode"]) + 1
        result.append({
            "shikimori_id": row["shikimori_id"],
            "title": row["title"],
            "poster_url": row["poster_url"] or "",
            "genres": genres,
            "voice_label": row["voice_label"] or "",
            "translation_id": row["translation_id"] or "0",
            "quality": row["quality"] or 720,
            "last_episode": row["last_episode"] or 1,
            "total_episodes": row["total_episodes"] or 0,
            "next_episode": next_ep,
            "image": row["poster_url"] or "",
            "description": (
                f"Продолжить с серии {next_ep}"
                + (f" · {row['quality']}p" if row["quality"] else "")
            ),
        })
    return result


# =====================================================
# Video cache
# =====================================================

def get_cached_video(shikimori_id: str, translation_id: str, episode: int, quality: int):
    con = get_connection()
    cur = con.execute(
        "SELECT owner_id, video_id FROM video_cache WHERE shikimori_id=? AND translation_id=? AND episode=? AND quality=?",
        (shikimori_id, translation_id, episode, quality)
    )
    row = cur.fetchone()
    if not row:
        return None
    return {"owner_id": row["owner_id"], "video_id": row["video_id"]}


def save_cached_video(shikimori_id: str, translation_id: str, episode: int,
                      quality: int, owner_id: int, video_id: int):
    con = get_connection()
    con.execute(
        "INSERT OR REPLACE INTO video_cache (shikimori_id, translation_id, episode, quality, owner_id, video_id) VALUES (?, ?, ?, ?, ?, ?)",
        (shikimori_id, translation_id, episode, quality, owner_id, video_id)
    )
    con.commit()


def delete_cached_video(shikimori_id: str, translation_id: str, episode: int, quality: int):
    con = get_connection()
    con.execute(
        "DELETE FROM video_cache WHERE shikimori_id=? AND translation_id=? AND episode=? AND quality=?",
        (shikimori_id, translation_id, episode, quality)
    )
    con.commit()


def get_video_cache_count() -> int:
    con = get_connection()
    cur = con.execute("SELECT COUNT(*) as c FROM video_cache")
    row = cur.fetchone()
    return row["c"] if row else 0


# =====================================================
# Upload locks
# =====================================================

_LOCKS: set[str] = set()
_LOCKS_MUTEX = threading.Lock()


def acquire_lock(cache_key: str) -> bool:
    with _LOCKS_MUTEX:
        if cache_key in _LOCKS:
            return False
        _LOCKS.add(cache_key)
        return True


def release_lock(cache_key: str):
    with _LOCKS_MUTEX:
        _LOCKS.discard(cache_key)


def is_locked(cache_key: str) -> bool:
    with _LOCKS_MUTEX:
        return cache_key in _LOCKS


# =====================================================
# Admins
# =====================================================

def is_admin(user_id: int) -> bool:
    con = get_connection()
    cur = con.execute("SELECT 1 FROM admins WHERE user_id=?", (user_id,))
    return cur.fetchone() is not None


def add_admin(user_id: int):
    con = get_connection()
    con.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (user_id,))
    con.commit()


def remove_admin(user_id: int):
    con = get_connection()
    con.execute("DELETE FROM admins WHERE user_id=?", (user_id,))
    con.commit()


def get_all_admins() -> list[int]:
    con = get_connection()
    cur = con.execute("SELECT user_id FROM admins")
    return [row["user_id"] for row in cur.fetchall()]


# =====================================================
# Download stats
# =====================================================

def log_download_stat(user_id: int, title: str, episode: int, quality: int,
                      file_size_mb: float, duration_sec: float, from_cache: bool = False):
    speed_mbps = (file_size_mb / duration_sec) if duration_sec > 0 else 0
    con = get_connection()
    con.execute(
        "INSERT INTO download_stats (user_id, title, episode, quality, file_size_mb, duration_sec, speed_mbps, from_cache) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, title, episode, quality, file_size_mb, duration_sec, speed_mbps, int(from_cache))
    )
    con.commit()


def get_bot_stats() -> dict:
    con = get_connection()

    cur = con.execute("SELECT COUNT(DISTINCT user_id) as c FROM watched")
    total_users = cur.fetchone()["c"] or 0

    cur = con.execute("SELECT COUNT(DISTINCT user_id) as c FROM users WHERE first_seen >= datetime('now', '-1 day')")
    new_users_24h = cur.fetchone()["c"] or 0

    cur = con.execute("SELECT COUNT(DISTINCT user_id) as c FROM users WHERE first_seen >= datetime('now', '-7 days')")
    new_users_7d = cur.fetchone()["c"] or 0

    cur = con.execute("SELECT SUM(file_size_mb) as s FROM download_stats WHERE from_cache=0")
    total_traffic_mb = cur.fetchone()["s"] or 0

    cur = con.execute("SELECT MIN(speed_mbps) as mn, MAX(speed_mbps) as mx, AVG(speed_mbps) as av FROM download_stats WHERE from_cache=0 AND speed_mbps > 0")
    row = cur.fetchone()
    min_speed = row["mn"] or 0
    max_speed = row["mx"] or 0
    avg_speed = row["av"] or 0

    cur = con.execute("SELECT COUNT(*) as c FROM download_stats WHERE from_cache=0")
    total_downloads = cur.fetchone()["c"] or 0

    cur = con.execute("SELECT COUNT(*) as c FROM download_stats WHERE from_cache=1")
    cache_hits = cur.fetchone()["c"] or 0

    cur = con.execute("SELECT COUNT(*) as c FROM watched")
    total_watched = cur.fetchone()["c"] or 0

    cur = con.execute("SELECT COUNT(*) as c FROM anime_subscriptions WHERE paused=0")
    active_subs = cur.fetchone()["c"] or 0

    return {
        "total_users": total_users,
        "new_users_24h": new_users_24h,
        "new_users_7d": new_users_7d,
        "total_traffic_mb": total_traffic_mb,
        "min_speed_mbps": min_speed,
        "max_speed_mbps": max_speed,
        "avg_speed_mbps": avg_speed,
        "total_downloads": total_downloads,
        "cache_hits": cache_hits,
        "cache_size": get_video_cache_count(),
        "total_watched": total_watched,
        "active_subscriptions": active_subs,
    }


# =====================================================
# Users tracking
# =====================================================

def touch_user(user_id: int):
    con = get_connection()
    con.execute(
        "INSERT INTO users (user_id) VALUES (?) ON CONFLICT(user_id) DO UPDATE SET last_seen=CURRENT_TIMESTAMP",
        (user_id,)
    )
    con.commit()


def get_all_user_ids() -> list[int]:
    con = get_connection()
    cur = con.execute("SELECT user_id FROM users ORDER BY first_seen DESC")
    return [row["user_id"] for row in cur.fetchall()]


# =====================================================
# Подписки на аниме (уведомления о новых сериях)
# =====================================================

def subscribe_anime(user_id: int, shikimori_id: str, title: str,
                    translation_id: str, voice_label: str,
                    last_known_episode: int, quality: int = 720,
                    poster_url: str = "") -> bool:
    """Подписывает пользователя на уведомления о новых сериях. Возвращает True если новая подписка."""
    con = get_connection()
    cur = con.execute(
        "SELECT id FROM anime_subscriptions WHERE user_id=? AND shikimori_id=? AND translation_id=?",
        (user_id, shikimori_id, translation_id)
    )
    existing = cur.fetchone()
    if existing:
        con.execute(
            "UPDATE anime_subscriptions SET paused=0 WHERE user_id=? AND shikimori_id=? AND translation_id=?",
            (user_id, shikimori_id, translation_id)
        )
        con.commit()
        return False
    con.execute(
        """
        INSERT INTO anime_subscriptions
            (user_id, shikimori_id, title, translation_id, voice_label, last_known_episode, quality, poster_url)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, shikimori_id, title, translation_id, voice_label, last_known_episode, quality, poster_url or "")
    )
    con.commit()
    return True


def unsubscribe_anime(user_id: int, shikimori_id: str, translation_id: str = None):
    """Отменяет подписку."""
    con = get_connection()
    if translation_id:
        con.execute(
            "DELETE FROM anime_subscriptions WHERE user_id=? AND shikimori_id=? AND translation_id=?",
            (user_id, shikimori_id, translation_id)
        )
    else:
        con.execute(
            "DELETE FROM anime_subscriptions WHERE user_id=? AND shikimori_id=?",
            (user_id, shikimori_id)
        )
    con.commit()


def get_user_subscriptions(user_id: int) -> list[dict]:
    con = get_connection()
    cur = con.execute(
        """
        SELECT shikimori_id, title, translation_id, voice_label, last_known_episode,
               quality, paused, poster_url, created_at
        FROM anime_subscriptions WHERE user_id=?
        ORDER BY created_at DESC
        """,
        (user_id,)
    )
    result = []
    for row in cur.fetchall():
        result.append({
            "shikimori_id": row["shikimori_id"],
            "title": row["title"],
            "translation_id": row["translation_id"],
            "voice_label": row["voice_label"],
            "last_known_episode": row["last_known_episode"],
            "quality": row["quality"],
            "paused": bool(row["paused"]),
            "poster_url": row["poster_url"] or "",
            "image": row["poster_url"] or "",
            "created_at": row["created_at"],
        })
    return result


def get_all_active_subscriptions() -> list[dict]:
    """Возвращает все активные подписки для фонового проверки."""
    con = get_connection()
    cur = con.execute(
        """
        SELECT id, user_id, shikimori_id, title, translation_id, voice_label,
               last_known_episode, quality, poster_url
        FROM anime_subscriptions WHERE paused=0
        ORDER BY id
        """
    )
    result = []
    for row in cur.fetchall():
        result.append({
            "id": row["id"],
            "user_id": row["user_id"],
            "shikimori_id": row["shikimori_id"],
            "title": row["title"],
            "translation_id": row["translation_id"],
            "voice_label": row["voice_label"],
            "last_known_episode": row["last_known_episode"],
            "quality": row["quality"],
            "poster_url": row["poster_url"] or "",
        })
    return result


def update_subscription_episode(sub_id: int, last_episode: int):
    """Обновляет номер последней известной серии."""
    con = get_connection()
    con.execute(
        "UPDATE anime_subscriptions SET last_known_episode=? WHERE id=?",
        (last_episode, sub_id)
    )
    con.commit()


def pause_subscription(user_id: int, shikimori_id: str):
    con = get_connection()
    con.execute(
        "UPDATE anime_subscriptions SET paused=1 WHERE user_id=? AND shikimori_id=?",
        (user_id, shikimori_id)
    )
    con.commit()


def resume_subscription(user_id: int, shikimori_id: str):
    con = get_connection()
    con.execute(
        "UPDATE anime_subscriptions SET paused=0 WHERE user_id=? AND shikimori_id=?",
        (user_id, shikimori_id)
    )
    con.commit()


def is_subscribed(user_id: int, shikimori_id: str, translation_id: str = None) -> bool:
    con = get_connection()
    if translation_id:
        cur = con.execute(
            "SELECT 1 FROM anime_subscriptions WHERE user_id=? AND shikimori_id=? AND translation_id=? AND paused=0",
            (user_id, shikimori_id, translation_id)
        )
    else:
        cur = con.execute(
            "SELECT 1 FROM anime_subscriptions WHERE user_id=? AND shikimori_id=? AND paused=0",
            (user_id, shikimori_id)
        )
    return cur.fetchone() is not None


def log_notification_sent(user_id: int, shikimori_id: str, episode: int):
    con = get_connection()
    con.execute(
        "INSERT INTO notification_log (user_id, shikimori_id, episode) VALUES (?, ?, ?)",
        (user_id, shikimori_id, episode)
    )
    con.commit()
