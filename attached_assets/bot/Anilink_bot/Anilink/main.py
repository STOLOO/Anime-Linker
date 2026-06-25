import json
import time
import os
import tempfile
import threading
import random
from concurrent.futures import ThreadPoolExecutor

import vk_api
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType

import config
import storage
import keyboards
import parser as anime_parser
import recommender
import notifier as notifier_mod

from logger import log
import search_cache
from db import (
    init_db, set_session, get_session, clear_session,
    add_watched, set_rating, get_cached_video, save_cached_video,
    delete_cached_video,
    acquire_lock, release_lock, is_locked,
    is_favorite, toggle_favorite, get_favorites,
    get_continue_watching, save_progress, remove_progress,
    get_watched,
    is_admin, add_admin, get_all_admins, remove_admin,
    log_download_stat, get_bot_stats,
    touch_user, get_all_user_ids,
    get_video_cache_count,
    # Подписки
    subscribe_anime, unsubscribe_anime,
    get_user_subscriptions, get_all_active_subscriptions,
    update_subscription_episode, pause_subscription, resume_subscription,
    is_subscribed, log_notification_sent,
)

init_db()

vk_session = vk_api.VkApi(token=config.VK_TOKEN)
vk = vk_session.get_api()
longpoll = VkBotLongPoll(vk_session, config.GROUP_ID)

# ============================================================
# ПУЛЫ ПОТОКОВ
# ============================================================

VIDEO_WORKERS = 12
ROUTE_WORKERS = 80

video_executor = ThreadPoolExecutor(max_workers=VIDEO_WORKERS, thread_name_prefix="video")
route_executor = ThreadPoolExecutor(max_workers=ROUTE_WORKERS, thread_name_prefix="route")

_USER_LOCKS: dict[int, threading.Lock] = {}
_USER_LOCKS_GUARD = threading.Lock()


def _get_user_lock(user_id: int) -> threading.Lock:
    with _USER_LOCKS_GUARD:
        if user_id not in _USER_LOCKS:
            _USER_LOCKS[user_id] = threading.Lock()
        return _USER_LOCKS[user_id]


# ============================================================
# VK USER TOKEN
# ============================================================

try:
    vk_user_session = vk_api.VkApi(token=config.USER_TOKEN)
    vk_user = vk_user_session.get_api()
    log.info("✅ User token initialized")
except Exception as e:
    log.error(f"❌ Failed to init user token: {e}")
    vk_user = None


# ============================================================
# ПОДПИСКА НА АРХИВ
# ============================================================

_SUB_CACHE: dict[int, tuple[bool, float]] = {}
_SUB_CACHE_LOCK = threading.Lock()
_SUB_CACHE_TTL = 300


def check_subscription(user_id: int) -> bool:
    try:
        api = vk_user if vk_user else vk
        return bool(api.groups.isMember(
            group_id=config.STORAGE_GROUP_ID,
            user_id=user_id,
            extended=1,
        ))
    except Exception as e:
        if "203" in str(e) and vk_user:
            try:
                members = vk_user.groups.getMembers(
                    group_id=config.STORAGE_GROUP_ID, count=1, user_id=user_id
                )
                return user_id in members.get("items", [])
            except Exception:
                pass
        log.error(f"Subscription check failed for {user_id}: {e}")
        return False


def cached_check_subscription(peer_id: int, force_refresh: bool = False) -> bool:
    now = time.time()
    if not force_refresh:
        with _SUB_CACHE_LOCK:
            entry = _SUB_CACHE.get(peer_id)
        if entry and now - entry[1] < _SUB_CACHE_TTL:
            return entry[0]
    result = check_subscription(peer_id)
    with _SUB_CACHE_LOCK:
        _SUB_CACHE[peer_id] = (result, now)
    return result


def send_subscription_required(peer_id: int):
    keyboard = json.dumps({
        "inline": True,
        "buttons": [[{
            "action": {
                "type": "callback",
                "label": "✅ Я подписался!",
                "payload": json.dumps({"action": "check_subscribe"}),
            },
            "color": "positive",
        }]],
    })
    send(peer_id,
         "🔒 Для доступа к боту подпишись на архивную группу:\n\n"
         "📌 https://vk.ru/anilinkarchive\n\n"
         "После подписки нажми кнопку ниже.\n"
         "_(Заявка принимается в течение 30 секунд)_",
         keyboard=keyboard)


# ============================================================
# VK API HELPERS
# ============================================================

def _rand_id() -> int:
    return random.randint(1, 2_147_483_647)


def send(peer_id: int, text: str, keyboard: str = None,
         attachment: str = None) -> int:
    """Отправляет сообщение и возвращает message_id."""
    params = {"user_id": peer_id, "message": text, "random_id": _rand_id()}
    if keyboard:
        params["keyboard"] = keyboard
    if attachment:
        params["attachment"] = attachment
    try:
        return int(vk.messages.send(**params))
    except Exception:
        return 0


def send_template(peer_id: int, text: str, template: str):
    vk.messages.send(user_id=peer_id, message=text,
                     template=template, random_id=_rand_id())


def send_typing(peer_id: int):
    try:
        vk.messages.setActivity(user_id=peer_id, type="typing")
    except Exception:
        pass


def answer_event(event_id: str, user_id: int, peer_id: int, text: str = ""):
    try:
        event_data = {}
        if text:
            event_data = {"type": "show_snackbar", "text": text[:90]}
        vk.messages.sendMessageEventAnswer(
            event_id=event_id,
            user_id=user_id,
            peer_id=peer_id,
            event_data=json.dumps(event_data),
        )
    except Exception as e:
        log.warning(f"answer_event failed: {e}")


# ============================================================
# ПРОГРЕСС-БАР
# ============================================================

_PROGRESS_STEPS = {
    "searching":   ("🔍", 1, "Ищем видео..."),
    "downloading": ("📥", 2, "Скачиваем серию"),
    "processing":  ("⚙️", 3, "Обрабатываем"),
    "uploading":   ("📤", 4, "Загружаем в VK"),
    "sending":     ("📨", 5, "Отправляем"),
    "done":        ("✅", 5, "Готово!"),
    "cached":      ("⚡", 5, "Из кеша!"),
    "error":       ("❌", 0, "Ошибка"),
}
_PROGRESS_TOTAL = 5


def _bar(step: int, total: int = _PROGRESS_TOTAL) -> str:
    filled = min(step, total)
    return "▓" * filled + "░" * (total - filled)


_status_msgs: dict[int, list[int]] = {}   # peer_id → [msg_id, ...]


def send_video_status(peer_id: int, episode: int, quality: int,
                      status: str, extra: str = "") -> int:
    """Отправляет статус-сообщение и запоминает его ID для последующей очистки."""
    icon, step, label = _PROGRESS_STEPS.get(status, ("⏳", 1, "Обработка"))
    pct = int(step / _PROGRESS_TOTAL * 100)
    q_label = f"{quality}p" if quality else "—"
    lines = [
        f"{icon} {label}",
        "",
        f"📺 Серия {episode}  •  {q_label}",
        f"[{_bar(step)}] {pct}%",
    ]
    if extra:
        lines.append(f"ℹ️ {extra}")
    mid = send(peer_id, "\n".join(lines))
    if mid:
        _status_msgs.setdefault(peer_id, []).append(mid)
    return mid


def delete_status_messages(peer_id: int):
    """Удаляет все прогресс-бары пользователя из диалога."""
    ids = _status_msgs.pop(peer_id, [])
    if not ids:
        return
    try:
        vk.messages.delete(
            message_ids=",".join(str(i) for i in ids),
            delete_for_all=1,
            group_id=config.GROUP_ID,
        )
    except Exception as e:
        log.warning(f"delete_status_messages peer={peer_id}: {e}")


def detect_actual_quality(url: str, requested: int = 720) -> int:
    """
    Определяет реальное разрешение потока:
    - Смотрим на URL (содержит 1080/720/480)
    - Если m3u8 — парсим RESOLUTION из master playlist
    Возвращает фактическую высоту в пикселях.
    """
    if not url:
        return requested

    url_lower = url.lower()
    for q in (2160, 1080, 720, 480, 360):
        if str(q) in url_lower:
            return q
    for tag in ("fhd", "1080p"):
        if tag in url_lower:
            return 1080
    for tag in ("hd",):
        if tag in url_lower:
            return 720

    if ".m3u8" in url_lower:
        try:
            import requests as _req
            r = _req.get(url, timeout=6)
            text = r.text
            heights = [int(m.group(2))
                       for m in re.finditer(r'RESOLUTION=(\d+)x(\d+)', text)]
            if heights:
                return max(heights)
        except Exception:
            pass

    return requested


# ============================================================
# КАРТОЧКИ И СООБЩЕНИЯ
# ============================================================

def _anime_item(anime: dict) -> dict:
    return {
        "shikimori_id": anime.get("shikimori_id") or anime.get("id") or "",
        "title": anime.get("title", "—"),
        "original_title": anime.get("original_title", ""),
        "rating": anime.get("rating", ""),
        "year": anime.get("year", ""),
        "description": anime.get("description", "") or anime.get("short_description", ""),
        "genres": anime.get("genres", []) or [],
        "image": anime.get("image") or anime.get("poster_url") or anime.get("poster", ""),
        "poster_url": anime.get("poster_url") or anime.get("image") or anime.get("poster", ""),
        "translation_id": str(anime.get("translation_id", "0")),
        "voice_label": anime.get("voice_label", ""),
        "episode": int(anime.get("episode", 1) or 1),
        "total_episodes": int(anime.get("total_episodes", 0) or 0),
        "quality": int(anime.get("quality", 720) or 720),
        "next_episode": int(anime.get("next_episode", 0) or 0),
    }


def send_main_menu(peer_id: int, hint: str = ""):
    text = "🎌 AniLink — смотри аниме в VK\n\nВыбери действие:"
    if hint:
        text += f"\n\n{hint}"
    send(peer_id, text, keyboard=keyboards.make_main_menu())


def send_results_list(
    peer_id: int, results: list, page: int = 0,
    title: str = "🎌 Результаты поиска",
    primary_label: str = "▶ Смотреть",
    secondary_label: str = "❤️ В избранное",
    primary_action: str = "select_anime",
    secondary_action: str = "toggle_favorite",
    no_results_text: str = "😔 Ничего не найдено.",
):
    if not results:
        send(peer_id, no_results_text, keyboard=keyboards.make_main_menu())
        return

    carousel = keyboards.make_anime_carousel(
        results, page,
        primary_label=primary_label, secondary_label=secondary_label,
        primary_action=primary_action, secondary_action=secondary_action,
    )
    pages = max(1, (len(results) + 9) // 10)
    header = f"{title}\nНайдено: {len(results)} • Страница {page + 1}/{pages}"
    send_template(peer_id, text=header, template=carousel["template"])
    send(peer_id, "👆 Выбери карточку в карусели:", keyboard=carousel["keyboard"])


def send_search_results(peer_id: int, results: list, page: int = 0):
    send_results_list(peer_id, results, page=page, title="🔍 Результаты поиска",
                      no_results_text="😔 Ничего не найдено. Попробуй другой запрос.")


def send_anime_card(peer_id: int, anime: dict, favorite: bool = False):
    title = anime.get("title", "—")
    orig = anime.get("original_title", "")
    rating = anime.get("rating", "")
    year = anime.get("year", "")
    genres = anime.get("genres", [])
    description = anime.get("description", "") or anime.get("short_description", "")
    desc_short = description[:400] + "…" if len(description) > 400 else description

    stars = ""
    if rating:
        try:
            stars = f"⭐ {float(rating):.1f}/10"
        except Exception:
            stars = f"⭐ {rating}"

    lines = [f"🎬 {title}"]
    if orig and orig.lower() != title.lower():
        lines.append(f"({orig})")
    meta = []
    if year:
        meta.append(f"📅 {year}")
    if stars:
        meta.append(stars)
    if genres:
        meta.append("🏷 " + ", ".join(genres[:3]))
    if meta:
        lines.append("  ".join(meta))
    lines.append("")
    if desc_short:
        lines.append(desc_short)
    lines.append("\nВыбери действие:")

    send(peer_id, "\n".join(lines),
         keyboard=keyboards.make_anime_detail_keyboard(anime.get("shikimori_id"), favorite=favorite))


def send_voices(peer_id: int, anime: dict, voices: list, page: int = 0):
    title = anime.get("title", "—")
    rating = anime.get("rating", "")
    genres = anime.get("genres", [])
    year = anime.get("year", "")

    stars = ""
    if rating:
        try:
            stars = f"⭐ {float(rating):.1f}"
        except Exception:
            pass

    meta = []
    if year:
        meta.append(str(year))
    if stars:
        meta.append(stars)
    if genres:
        meta.append(", ".join(genres[:2]))

    shikimori_id = anime.get("shikimori_id")
    favorite = False
    subscribed = False
    if shikimori_id:
        try:
            favorite = is_favorite(peer_id, shikimori_id)
            subscribed = is_subscribed(peer_id, shikimori_id)
        except Exception:
            pass

    total = len(voices)
    text = (
        f"🎌 {title}\n"
        + ("  ".join(meta) + "\n" if meta else "")
        + f"\n🎙 Доступно озвучек: {total}\n"
        "Выбери озвучку:"
    )
    send(peer_id, text, keyboard=keyboards.make_voices_keyboard(voices, page,
                                                                favorite=favorite,
                                                                subscribed=subscribed))


def send_episode_selection(peer_id: int, total_episodes: int, voice_label: str,
                           quality: int = 720, page: int = 0):
    page_size = 12
    start = page * page_size + 1
    end = min(start + page_size - 1, total_episodes)
    text = (
        f"🎙 {voice_label}\n"
        f"⚙️ Качество: {quality}p\n"
        f"📺 Серии {start}–{end} из {total_episodes}\n\n"
        "Нажми номер серии или введи вручную:"
    )
    send(peer_id, text, keyboard=keyboards.make_episodes_keyboard(total_episodes, voice_label, page))


def send_help(peer_id: int):
    is_adm = is_admin(peer_id)
    text = (
        "📖 Как пользоваться AniLink\n\n"
        "🔍 Поиск — напиши название аниме\n"
        "   Пример: «Наруто», «Атака титанов»\n\n"
        "❤️ Избранное — сохранённые тайтлы\n\n"
        "🔔 Подписки — уведомления о новых сериях\n"
        "   Нажми «Подписаться» на экране озвучек\n\n"
        "📺 Продолжить — возобновить с нужной серии\n\n"
        "📜 История — что ты уже смотрел\n\n"
        "🎯 Рекомендации — подборка по истории\n\n"
        "🎲 Случайное — сюрприз!\n\n"
        "🏷 По жанрам — напиши #экшен #фэнтези\n\n"
        "✏️ Просто напиши название — сразу найдёт!\n\n"
        "⚡ Кеш — повторные серии отдаются мгновенно"
        + ("\n\n🛡 Ты администратор. Введи !админ для панели." if is_adm else "")
    )
    send(peer_id, text, keyboard=keyboards.make_main_menu())


# ============================================================
# ОБРАБОТЧИКИ ОСНОВНОГО ФЛОУ
# ============================================================

def _set_view(peer_id: int, view: str, results: list):
    session = get_session(peer_id)
    session.update({"view": view, "step": "choose_anime", "results": results})
    set_session(peer_id, session)
    return session


def handle_search(peer_id: int, query: str):
    query_norm = query.strip().lower()
    cache_key = f"search:{query_norm}"

    cached = search_cache.get(cache_key)
    if cached:
        log.info(f"SEARCH CACHE HIT | {query_norm}")
        set_session(peer_id, {"step": "choose_anime", "results": cached, "view": "search"})
        send_search_results(peer_id, cached, page=0)
        return

    send_typing(peer_id)
    send(peer_id, f"🔍 Ищу «{query}»...", keyboard=keyboards.make_empty_keyboard())
    results = anime_parser.search(query)

    if not results:
        send(peer_id, "😔 Ничего не найдено. Попробуй другой запрос или сокращённое название.",
             keyboard=keyboards.make_main_menu())
        return

    search_cache.set(cache_key, results)
    set_session(peer_id, {"step": "choose_anime", "results": results, "view": "search"})
    send_search_results(peer_id, results, page=0)


def handle_genre_search(peer_id: int, text: str):
    genre_ids = recommender.parse_genres_from_text(text)
    if not genre_ids:
        send(peer_id, "❓ Не распознал жанры.\nПример: #экшен #перерождение #фэнтези",
             keyboard=keyboards.make_main_menu())
        return

    send_typing(peer_id)
    send(peer_id, "🔍 Ищу по жанрам...", keyboard=keyboards.make_empty_keyboard())
    results = recommender.search_by_genres(genre_ids)

    if not results:
        send(peer_id, "😔 Не нашёл аниме с такими жанрами.", keyboard=keyboards.make_main_menu())
        return

    formatted = [
        {
            "shikimori_id": r.get("shikimori_id") or r.get("id"),
            "title": r.get("title", "—"),
            "original_title": r.get("original_title", ""),
            "rating": r.get("rating", ""),
            "description": r.get("description", ""),
            "genres": r.get("genres", []),
            "image": r.get("image") or r.get("poster_url", ""),
            "poster_url": r.get("poster_url") or r.get("image", ""),
            "year": r.get("year", ""),
        }
        for r in results[:20]
    ]
    set_session(peer_id, {"step": "choose_anime", "results": formatted, "view": "genre"})
    send_results_list(peer_id, formatted, page=0, title="🏷 По жанрам")


def handle_open_menu(peer_id: int):
    clear_session(peer_id)
    send_main_menu(peer_id)


def handle_open_popular(peer_id: int):
    send_typing(peer_id)
    send(peer_id, "🔥 Подбираю рекомендации...", keyboard=keyboards.make_empty_keyboard())
    recs = recommender.get_recommendations(peer_id)
    if not recs:
        send(peer_id, "Пока мало истории просмотров.\nПосмотри что-нибудь и попробуй снова!",
             keyboard=keyboards.make_main_menu())
        return
    formatted = [
        {
            "shikimori_id": r.get("shikimori_id") or r.get("id"),
            "title": r.get("title", "—"),
            "original_title": r.get("original_title", ""),
            "rating": r.get("rating", ""),
            "description": r.get("description", ""),
            "genres": r.get("genres", []),
            "image": r.get("image") or r.get("poster_url", ""),
            "poster_url": r.get("poster_url") or r.get("image", ""),
            "year": r.get("year", ""),
        }
        for r in recs[:20]
    ]
    set_session(peer_id, {"step": "choose_anime", "results": formatted, "view": "popular"})
    send_results_list(peer_id, formatted, page=0, title="🎯 Рекомендации для тебя")


def handle_open_random(peer_id: int):
    session = get_session(peer_id)
    candidates = session.get("results", [])
    if not candidates:
        candidates = recommender.get_recommendations(peer_id)[:20]
    if not candidates:
        send(peer_id, "Сначала посмотри несколько аниме — тогда появится случайная подборка.",
             keyboard=keyboards.make_main_menu())
        return
    item = random.choice(candidates[:20])
    result = _anime_item(item)
    _set_view(peer_id, "random", [result])
    send_results_list(peer_id, [result], page=0, title="🎲 Случайный выбор")


def handle_open_favorites(peer_id: int):
    favorites = get_favorites(peer_id)
    if not favorites:
        send(peer_id, "❤️ Избранное пока пустое.\nДобавляй тайтлы кнопкой «В избранное».",
             keyboard=keyboards.make_main_menu())
        return
    formatted = [_anime_item(f) for f in favorites]
    _set_view(peer_id, "favorites", formatted)
    send_results_list(peer_id, formatted, page=0, title="❤️ Избранное",
                      primary_label="▶ Смотреть", secondary_label="🗑 Удалить",
                      primary_action="select_anime", secondary_action="toggle_favorite")


def handle_open_continue(peer_id: int):
    items = get_continue_watching(peer_id)
    if not items:
        send(peer_id, "📺 Пока нечего продолжать.\nПосмотри что-нибудь — и здесь появится продолжение.",
             keyboard=keyboards.make_main_menu())
        return
    formatted = [_anime_item(item) for item in items]
    for i, item in enumerate(formatted):
        item["next_episode"]   = items[i].get("next_episode", 0)
        item["episode"]        = items[i].get("next_episode", 0)
        item["translation_id"] = items[i].get("translation_id", "0")
        item["voice_label"]    = items[i].get("voice_label", "")
        item["quality"]        = items[i].get("quality", 720)
        item["total_episodes"] = items[i].get("total_episodes", 0)
    _set_view(peer_id, "continue", formatted)
    send_results_list(peer_id, formatted, page=0, title="📺 Продолжить просмотр",
                      primary_label="▶ Продолжить", secondary_label="❤️ В избранное",
                      primary_action="continue_watch", secondary_action="toggle_favorite")


# ============================================================
# ИСТОРИЯ ПРОСМОТРОВ
# ============================================================

def handle_open_history(peer_id: int):
    watched = get_watched(peer_id)
    if not watched:
        send(peer_id, "📜 История пустая. Посмотри что-нибудь!",
             keyboard=keyboards.make_main_menu())
        return

    lines = ["📜 Твоя история просмотров\n"]
    for i, w in enumerate(watched[:20], 1):
        title = w.get("title", "—")
        rating = w.get("rating")
        rating_str = f" ⭐{rating:.0f}" if rating else ""
        lines.append(f"{i}. {title}{rating_str}")

    if len(watched) > 20:
        lines.append(f"\n…и ещё {len(watched) - 20} тайтлов")

    lines.append(f"\nВсего просмотрено: {len(watched)}")
    send(peer_id, "\n".join(lines), keyboard=keyboards.make_history_keyboard())


def handle_clear_history(peer_id: int):
    from db import get_connection
    con = get_connection()
    cur = con.execute("SELECT COUNT(*) as c FROM watched WHERE user_id=?", (peer_id,))
    count = cur.fetchone()["c"] or 0
    con.execute("DELETE FROM watched WHERE user_id=?", (peer_id,))
    con.commit()
    send(peer_id, f"🗑 История очищена! Удалено {count} записей.",
         keyboard=keyboards.make_main_menu())


# ============================================================
# ПОДПИСКИ НА НОВЫЕ СЕРИИ
# ============================================================

def handle_open_subscriptions(peer_id: int):
    subs = get_user_subscriptions(peer_id)
    if not subs:
        send(peer_id,
             "🔔 У тебя нет активных подписок.\n\n"
             "Чтобы подписаться на уведомления о новых сериях:\n"
             "1. Найди аниме\n"
             "2. Выбери озвучку\n"
             "3. Нажми «🔔 Подписаться»",
             keyboard=keyboards.make_main_menu())
        return

    active = sum(1 for s in subs if not s["paused"])
    paused = sum(1 for s in subs if s["paused"])
    header = (
        f"🔔 Мои подписки\n"
        f"Активных: {active}  •  Пауза: {paused}\n\n"
        "Нажми на тайтл для управления:"
    )
    session = get_session(peer_id)
    session["sub_list"] = subs
    set_session(peer_id, session)
    send(peer_id, header, keyboard=keyboards.make_subscriptions_keyboard(subs))


def handle_toggle_subscription(peer_id: int, session: dict):
    """Подписаться/отписаться на текущую озвучку."""
    voice = session.get("selected_voice") or {}
    anime = session.get("anime") or {}
    shikimori_id = str(session.get("shikimori_id") or anime.get("shikimori_id") or "")
    title = session.get("title") or anime.get("title") or "—"
    translation_id = str(voice.get("translation_id") or "0")
    voice_label = voice.get("label") or "Озвучка"
    quality = int(session.get("selected_quality") or 720)
    total_episodes = int(session.get("total_episodes") or voice.get("episodes_count") or 0)
    poster_url = anime.get("poster_url") or anime.get("image") or ""

    if not shikimori_id:
        send(peer_id, "⚠️ Не удалось определить аниме.", keyboard=keyboards.make_main_menu())
        return

    already = is_subscribed(peer_id, shikimori_id, translation_id)
    if already:
        unsubscribe_anime(peer_id, shikimori_id, translation_id)
        send(peer_id,
             f"🔕 Отписался от «{title}» [{voice_label}]",
             keyboard=keyboards.make_voices_keyboard(
                 session.get("voices", []),
                 session.get("voices_page", 0),
                 favorite=is_favorite(peer_id, shikimori_id),
                 subscribed=False,
             ))
    else:
        is_new = subscribe_anime(
            peer_id, shikimori_id, title, translation_id, voice_label,
            last_known_episode=total_episodes, quality=quality, poster_url=poster_url
        )
        msg = (
            f"🔔 Подписка активна!\n\n"
            f"🎌 {title}\n"
            f"🎙 {voice_label}\n\n"
            f"Бот уведомит тебя когда выйдет новая серия.\n"
            f"Проверка каждые ~15 минут."
        )
        send(peer_id, msg,
             keyboard=keyboards.make_voices_keyboard(
                 session.get("voices", []),
                 session.get("voices_page", 0),
                 favorite=is_favorite(peer_id, shikimori_id),
                 subscribed=True,
             ))


def handle_sub_manage(peer_id: int, idx: int, session: dict):
    subs = session.get("sub_list", [])
    if idx < 0 or idx >= len(subs):
        handle_open_subscriptions(peer_id)
        return
    sub = subs[idx]
    title = sub.get("title", "—")
    voice = sub.get("voice_label", "—")
    ep = sub.get("last_known_episode", 0)
    paused = sub.get("paused", False)
    status = "⏸ На паузе" if paused else "✅ Активна"

    text = (
        f"🔔 Управление подпиской\n\n"
        f"🎌 {title}\n"
        f"🎙 {voice}\n"
        f"📺 Последняя известная серия: {ep}\n"
        f"Статус: {status}"
    )
    send(peer_id, text, keyboard=keyboards.make_sub_manage_keyboard(sub, idx))


def handle_sub_toggle_pause(peer_id: int, payload: dict):
    sid = payload.get("sid", "")
    tid = payload.get("tid", "0")
    subs = get_user_subscriptions(peer_id)
    sub = next((s for s in subs if s["shikimori_id"] == sid and s["translation_id"] == str(tid)), None)
    if not sub:
        send(peer_id, "Подписка не найдена.", keyboard=keyboards.make_main_menu())
        return

    if sub["paused"]:
        resume_subscription(peer_id, sid)
        send(peer_id, f"▶ Подписка на «{sub['title']}» возобновлена!",
             keyboard=keyboards.make_main_menu())
    else:
        pause_subscription(peer_id, sid)
        send(peer_id, f"⏸ Подписка на «{sub['title']}» поставлена на паузу.",
             keyboard=keyboards.make_main_menu())


def handle_sub_delete(peer_id: int, payload: dict):
    sid = payload.get("sid", "")
    tid = payload.get("tid", None)
    subs = get_user_subscriptions(peer_id)
    sub = next((s for s in subs if s["shikimori_id"] == sid), None)
    title = sub["title"] if sub else "тайтл"
    unsubscribe_anime(peer_id, sid, str(tid) if tid else None)
    send(peer_id, f"🗑 Отписался от «{title}».", keyboard=keyboards.make_main_menu())


def handle_unsub_all(peer_id: int):
    subs = get_user_subscriptions(peer_id)
    for s in subs:
        unsubscribe_anime(peer_id, s["shikimori_id"])
    send(peer_id, f"🗑 Отписался от всех тайтлов ({len(subs)} шт.).",
         keyboard=keyboards.make_main_menu())


# ============================================================
# УВЕДОМЛЕНИЕ → ЗАПУСТИТЬ СЕРИЮ
# ============================================================

def handle_notify_watch(peer_id: int, payload: dict):
    """Пользователь нажал «Смотреть сейчас» в уведомлении о новой серии."""
    sid = payload.get("sid")
    ep = int(payload.get("ep", 1))
    tid = str(payload.get("tid", "0"))

    if not sid:
        send_main_menu(peer_id)
        return

    # Пробуем восстановить сессию из «продолжить смотреть»
    continue_items = get_continue_watching(peer_id)
    matched = next((c for c in continue_items if c["shikimori_id"] == str(sid)), None)

    if matched:
        selected_voice = {
            "translation_id": tid,
            "label": matched.get("voice_label", "Озвучка"),
            "episodes_count": matched.get("total_episodes", 0),
        }
        sess = {
            "step": "choose_episode",
            "shikimori_id": sid,
            "title": matched.get("title", "Аниме"),
            "genres": matched.get("genres", []),
            "selected_voice": selected_voice,
            "selected_quality": matched.get("quality", 720),
            "total_episodes": matched.get("total_episodes", 0),
            "anime": matched,
            "current_episode": ep,
        }
        set_session(peer_id, sess)
        send_video_status(peer_id, ep, matched.get("quality", 720), "searching",
                          "Запускаю из уведомления...")
        video_executor.submit(handle_episode_selected, peer_id, ep, sess)
    else:
        # Нет истории — просто сообщаем
        send(peer_id,
             f"⚠️ Не нашёл информацию об озвучке.\n"
             f"Найди аниме через поиск и выбери серию {ep}.",
             keyboard=keyboards.make_main_menu())


# ============================================================
# ИЗБРАННОЕ / ПРОДОЛЖЕНИЕ
# ============================================================

def handle_toggle_favorite(peer_id: int, payload: dict, session: dict):
    idx = payload.get("idx")
    results = session.get("results", [])
    item = None
    if isinstance(idx, int) and 0 <= idx < len(results):
        item = results[idx]
    elif session.get("anime"):
        item = session.get("anime")

    if not item:
        send(peer_id, "Не удалось определить тайтл.", keyboard=keyboards.make_main_menu())
        return

    item = _anime_item(item)
    sid = item.get("shikimori_id")
    title = item.get("title", "—")

    if not sid:
        send(peer_id, "У тайтла нет ID.", keyboard=keyboards.make_main_menu())
        return

    added = toggle_favorite(peer_id, sid, title,
                            poster_url=item.get("poster_url") or item.get("image", ""),
                            genres=item.get("genres", []))

    msg = f"❤️ «{title}» добавлено в избранное!" if added else f"🗑 «{title}» удалено из избранного."
    send(peer_id, msg, keyboard=keyboards.make_main_menu())

    if session.get("view") == "favorites":
        handle_open_favorites(peer_id)


def handle_continue_watch(peer_id: int, payload: dict, session: dict):
    idx = payload.get("idx")
    results = session.get("results", [])
    if not isinstance(idx, int) or idx < 0 or idx >= len(results):
        send(peer_id, "Не удалось продолжить просмотр.", keyboard=keyboards.make_main_menu())
        return

    item = _anime_item(results[idx])
    sid = item.get("shikimori_id")
    if not sid:
        send(peer_id, "У тайтла нет ID.", keyboard=keyboards.make_main_menu())
        return

    next_ep = int(item.get("next_episode", 0) or 0)
    if next_ep <= 0:
        next_ep = int(item.get("episode", 1) or 1)
    total = int(item.get("total_episodes", 0) or 0)
    if total and next_ep > total:
        next_ep = total

    selected_voice = {
        "translation_id": str(item.get("translation_id", "0")),
        "label": item.get("voice_label", "Озвучка"),
        "episodes_count": total or 0,
    }
    new_session = {
        "step": "choose_episode",
        "anime": item,
        "selected_voice": selected_voice,
        "selected_quality": int(item.get("quality", 720) or 720),
        "total_episodes": total or 0,
        "shikimori_id": sid,
        "genres": item.get("genres", []),
        "title": item.get("title", "Аниме"),
        "episodes_page": 0,
        "current_episode": next_ep,
        "view": "continue",
        "results": results,
    }
    set_session(peer_id, new_session)
    send_video_status(peer_id, next_ep, int(item.get("quality", 720)), "searching")
    video_executor.submit(handle_episode_selected, peer_id, next_ep, new_session)


def handle_anime_selected(peer_id: int, idx: int, session: dict):
    results = session.get("results", [])
    if idx >= len(results):
        send(peer_id, "❌ Ошибка выбора.", keyboard=keyboards.make_main_menu())
        clear_session(peer_id)
        return

    anime = _anime_item(results[idx])
    shikimori_id = anime.get("shikimori_id")
    title = anime.get("title", "—")

    if not shikimori_id:
        send(peer_id, "😔 Нет ID в Shikimori.", keyboard=keyboards.make_main_menu())
        return

    try:
        favorite = is_favorite(peer_id, shikimori_id)
    except Exception:
        favorite = False

    send_anime_card(peer_id, anime, favorite=favorite)
    send_typing(peer_id)
    send(peer_id, f"⏳ Загружаю озвучки для «{title}»...", keyboard=keyboards.make_empty_keyboard())

    voices = anime_parser.get_voices(
        shikimori_id, episode=1,
        title=title,
        original_title=anime.get("original_title", ""),
    )
    if not voices:
        send(peer_id, "😔 Озвучки не найдены.", keyboard=keyboards.make_main_menu())
        clear_session(peer_id)
        return

    total_episodes = voices[0].get("episodes_count", 0) if voices else 0

    # Если первая озвучка — AniLibria → ставим 1080p по умолчанию
    default_quality = 1080 if voices and voices[0].get("source") == "anilibria" else 720

    session.update({
        "step": "choose_voice",
        "anime": anime,
        "voices": voices,
        "total_episodes": total_episodes,
        "shikimori_id": shikimori_id,
        "genres": anime.get("genres", []),
        "title": title,
        "selected_quality": default_quality,
        "voices_page": 0,
        "episodes_page": 0,
        "view": "anime",
    })
    set_session(peer_id, session)
    send_voices(peer_id, anime, voices, page=0)


def handle_voice_selected(peer_id: int, idx: int, session: dict):
    voices = session.get("voices", [])
    if idx >= len(voices):
        send(peer_id, "❌ Ошибка выбора озвучки.", keyboard=keyboards.make_main_menu())
        return

    voice = voices[idx]
    total = voice.get("episodes_count") or session.get("total_episodes") or 1

    # Автоматически выставляем максимальное качество для выбранной озвучки
    max_q = int(voice.get("max_quality") or 720)
    quality = max_q  # 1080 для AniLibria, 720 для Kodik

    session.update({"selected_voice": voice, "total_episodes": total,
                    "step": "choose_episode", "episodes_page": 0,
                    "selected_quality": quality})
    set_session(peer_id, session)
    send_episode_selection(peer_id, total, voice.get("label", "—"), quality, page=0)


def handle_quality_selection(peer_id: int, session: dict):
    voice = session.get("selected_voice", {})
    shikimori_id  = session.get("shikimori_id", "")
    translation_id = str(voice.get("translation_id") or "0")
    current_q     = session.get("selected_quality", 720)
    source        = voice.get("source", "kodik")

    # Определяем доступные качества для текущей озвучки
    if source in ("anilibria", "smotret"):
        available = [1080, 720, 480]
    else:
        available = [360, 480, 720]

    label_extra = "🔥 До 1080p" if source in ("anilibria", "smotret") else "Макс 720p (Kodik)"
    send(peer_id,
         f"⚙️ Качество видео\n"
         f"Озвучка: {voice.get('label', '—')}\n"
         f"{label_extra}\n\n"
         f"Выбери качество:",
         keyboard=keyboards.make_quality_keyboard(current_q, available=available))


def handle_set_quality(peer_id: int, quality: int, session: dict):
    session.update({"selected_quality": quality, "step": "choose_episode"})
    set_session(peer_id, session)
    total = session.get("total_episodes") or 1
    voice = session.get("selected_voice", {})
    page = session.get("episodes_page", 0)
    send_episode_selection(peer_id, total, voice.get("label", "—"), quality, page)


def handle_episode_selected(peer_id: int, episode: int, session: dict):
    voice = session.get("selected_voice", {})
    shikimori_id = session.get("shikimori_id")
    title = session.get("title", "Аниме")
    genres = session.get("genres", [])
    quality = session.get("selected_quality", 720)
    total_episodes = session.get("total_episodes", 1)

    translation_id = str(voice.get("translation_id", "0"))
    ep_title = f"{title} — Серия {episode} ({quality}p) [{voice.get('label', '')}]"
    lock_key = f"{shikimori_id}:{translation_id}:{episode}:{quality}"

    session["current_episode"] = episode
    set_session(peer_id, session)

    try:
        # ── Проверяем кеш ──────────────────────────────────
        cached = get_cached_video(str(shikimori_id), translation_id, episode, quality)
        if cached:
            log.info(f"CACHE HIT | {title} ep={episode} — проверяем VK")
            send_video_status(peer_id, episode, quality, "searching", "Проверяю кеш...")

            vk_ok = storage.check_vk_video_available(cached["owner_id"], cached["video_id"])
            if not vk_ok:
                log.warning(f"CACHE INVALID | {title} ep={episode} — видео удалено в VK")
                delete_cached_video(str(shikimori_id), translation_id, episode, quality)
                delete_status_messages(peer_id)
                send(peer_id, "⚠️ Кешированное видео удалено в VK. Перекачиваю...",
                     keyboard=keyboards.make_empty_keyboard())
                cached = None
            else:
                poster = session.get("anime", {}).get("poster_url") or session.get("anime", {}).get("image", "")
                send_video_status(peer_id, episode, quality, "sending")
                storage.forward_video(vk, cached["owner_id"], cached["video_id"], peer_id)
                save_progress(peer_id, str(shikimori_id), title, episode,
                              translation_id=translation_id, quality=quality,
                              total_episodes=total_episodes, genres=genres,
                              voice_label=voice.get("label", ""), poster_url=poster)
                try:
                    log_download_stat(peer_id, title, episode, quality, 0, 0, from_cache=True)
                except Exception:
                    pass

                # Удаляем все прогресс-сообщения перед финальным
                delete_status_messages(peer_id)
                subscribed = is_subscribed(peer_id, str(shikimori_id), translation_id)
                send(peer_id,
                     f"⚡ Серия {episode} ({quality}p) — из кеша!",
                     keyboard=keyboards.make_player_keyboard(
                         episode, total_episodes, shikimori_id,
                         favorite=is_favorite(peer_id, str(shikimori_id)),
                         subscribed=subscribed))
                return

        # ── Новая загрузка ──────────────────────────────────
        if is_locked(lock_key):
            delete_status_messages(peer_id)
            send(peer_id, "⏳ Серия уже загружается другим пользователем. Подожди...",
                 keyboard=keyboards.make_main_menu())
            return

        if not acquire_lock(lock_key):
            delete_status_messages(peer_id)
            send(peer_id, "⏳ Серия уже загружается. Подожди немного.",
                 keyboard=keyboards.make_main_menu())
            return

        send_video_status(peer_id, episode, quality, "searching")

        log.info(f"GET LINK | {ep_title}")
        video_url = anime_parser.get_video_link(shikimori_id, episode, translation_id, quality)
        if not video_url:
            delete_status_messages(peer_id)
            send(peer_id, "😔 Не удалось получить ссылку. Попробуй другое качество.",
                 keyboard=keyboards.make_main_menu())
            return

        # Определяем реальное качество потока
        real_quality = detect_actual_quality(video_url, requested=quality)
        if real_quality != quality:
            log.info(f"QUALITY DETECTED | requested={quality}p actual={real_quality}p")
            quality = real_quality
            ep_title = f"{title} — Серия {episode} ({quality}p) [{voice.get('label', '')}]"

        fd, tmp_file = tempfile.mkstemp(suffix=".mp4")
        os.close(fd)

        send_video_status(peer_id, episode, quality, "downloading",
                          f"Реальное качество: {quality}p")
        log.info(f"FFMPEG START | {ep_title}")

        ok, file_size_mb, dl_duration = storage.convert_m3u8_to_mp4(video_url, tmp_file)

        if not ok:
            try:
                os.unlink(tmp_file)
            except Exception:
                pass
            delete_status_messages(peer_id)
            send(peer_id, "❌ Ошибка скачивания. Попробуй другое качество или позже.",
                 keyboard=keyboards.make_main_menu())
            return

        dl_speed = file_size_mb / dl_duration if dl_duration > 0 else 0

        if storage.is_opening_enabled():
            send_video_status(peer_id, episode, quality, "processing", "Удаляю опенинг...")
            anime_data = session.get("anime", {})
            tmp_file = storage.remove_opening_aniskip(
                tmp_file, title, episode,
                mal_id=shikimori_id,
                original_title=anime_data.get("original_title", ""),
            )

        send_video_status(peer_id, episode, quality, "uploading",
                          f"{file_size_mb:.0f} MB  •  ⬇️ {dl_speed:.1f} MB/s")
        log.info(f"UPLOAD | {ep_title}")

        up_start = time.time()
        result = storage.upload_local_file_to_vk(ep_title, tmp_file)
        up_duration = time.time() - up_start

        try:
            os.unlink(tmp_file)
        except Exception:
            pass

        if not result:
            delete_status_messages(peer_id)
            send(peer_id, "❌ Не удалось загрузить в VK. Попробуй позже.",
                 keyboard=keyboards.make_main_menu())
            return

        save_cached_video(str(shikimori_id), translation_id, episode, quality,
                          int(result["owner_id"]), int(result["video_id"]))

        send_video_status(peer_id, episode, quality, "sending")
        storage.forward_video(vk, result["owner_id"], result["video_id"], peer_id)

        poster = session.get("anime", {}).get("poster_url") or session.get("anime", {}).get("image", "")
        save_progress(peer_id, str(shikimori_id), title, episode,
                      translation_id=translation_id, quality=quality,
                      total_episodes=total_episodes, genres=genres,
                      voice_label=voice.get("label", ""), poster_url=poster)

        if shikimori_id:
            add_watched(peer_id, shikimori_id, title, genres)

        try:
            total_time = dl_duration + up_duration
            log_download_stat(peer_id, title, episode, quality,
                              file_size_mb=file_size_mb, duration_sec=total_time, from_cache=False)
        except Exception:
            pass

        total_time = dl_duration + up_duration
        subscribed = is_subscribed(peer_id, str(shikimori_id), translation_id)

        # Удаляем все прогресс-сообщения перед финальным результатом
        delete_status_messages(peer_id)
        send(peer_id,
             f"✅ {title}\n"
             f"Серия {episode}  •  {quality}p  •  {voice.get('label', '')}\n"
             f"⬇️ {dl_speed:.1f} MB/s  •  ⏱ {total_time:.0f}с",
             keyboard=keyboards.make_player_keyboard(
                 episode, total_episodes, shikimori_id,
                 favorite=is_favorite(peer_id, str(shikimori_id)),
                 subscribed=subscribed))
        log.info(f"DONE | user={peer_id} | {ep_title} | {total_time:.1f}s")

    except Exception as e:
        log.exception(f"EPISODE ERROR | {e}")
        delete_status_messages(peer_id)
        send(peer_id, "⚠️ Ошибка обработки серии. Попробуй ещё раз.",
             keyboard=keyboards.make_main_menu())
    finally:
        release_lock(lock_key)


def handle_season_download(peer_id: int, ep_from: int, ep_to: int, session: dict):
    """
    Скачивает серии ep_from..ep_to, склеивает в один MP4 с главами,
    загружает в VK и пересылает пользователю.
    Если результат > 1.7 ГБ — автоматически делит на части.
    """
    voice         = session.get("selected_voice", {})
    shikimori_id  = session.get("shikimori_id", "")
    title         = session.get("title", "Аниме")
    quality       = session.get("selected_quality", 720)
    translation_id = str(voice.get("translation_id", "0"))
    voice_label   = voice.get("label", "")

    total_eps = ep_to - ep_from + 1
    MAX_SIZE_MB = 1700  # Запас до лимита VK 2 ГБ

    log.info(f"SEASON DL START | {title} | ep{ep_from}–{ep_to} | {quality}p | {voice_label}")

    # ── Шаг 1: скачиваем серии ──────────────────────────────────
    downloaded: list[tuple[int, str]] = []   # [(ep_num, tmp_path)]
    cumulative_mb = 0.0

    for ep in range(ep_from, ep_to + 1):
        send_video_status(peer_id, ep, quality, "downloading",
                          f"Серия {ep}/{ep_to}  ({len(downloaded)}/{total_eps} готово)")
        try:
            url = anime_parser.get_video_link(shikimori_id, ep, translation_id, quality)
            if not url:
                log.warning(f"SEASON DL | ep{ep} no url, skip")
                continue

            fd, tmp = tempfile.mkstemp(suffix=f"_ep{ep:03d}.mp4")
            os.close(fd)
            ok, sz_mb, _ = storage.convert_m3u8_to_mp4(url, tmp)
            if not ok or not os.path.exists(tmp):
                try: os.unlink(tmp)
                except: pass
                continue

            downloaded.append((ep, tmp))
            cumulative_mb += sz_mb
            log.info(f"SEASON DL ep{ep} OK | {sz_mb:.1f}MB | total={cumulative_mb:.1f}MB")
        except Exception as e:
            log.warning(f"SEASON DL ep{ep} error: {e}")

    if not downloaded:
        delete_status_messages(peer_id)
        send(peer_id, "😔 Не удалось скачать ни одной серии.", keyboard=keyboards.make_main_menu())
        return

    # ── Шаг 2: разбиваем на части если нужно ──────────────────
    # Делим по накопленному размеру порций ~1.5 ГБ
    parts: list[list[tuple[int, str]]] = []
    current_part: list[tuple[int, str]] = []
    current_size = 0.0

    for ep_num, path in downloaded:
        ep_mb = os.path.getsize(path) / (1024 * 1024)
        if current_part and current_size + ep_mb > MAX_SIZE_MB:
            parts.append(current_part)
            current_part = []
            current_size = 0.0
        current_part.append((ep_num, path))
        current_size += ep_mb

    if current_part:
        parts.append(current_part)

    total_parts = len(parts)
    videos_sent = 0

    # ── Шаг 3: склеиваем и отправляем каждую часть ─────────────
    for part_idx, part_eps in enumerate(parts, 1):
        eps_in_part = [ep for ep, _ in part_eps]
        part_label  = (f" Часть {part_idx}/{total_parts}" if total_parts > 1 else "")
        ep_range    = f"Серии {eps_in_part[0]}–{eps_in_part[-1]}"

        send_video_status(peer_id, 0, quality, "processing",
                          f"Склеиваю{part_label}: {ep_range}...")

        fd, concat_out = tempfile.mkstemp(suffix=f"_s{part_idx}.mp4")
        os.close(fd)

        ok = storage.concat_with_chapters(part_eps, concat_out, anime_title=title)
        if not ok:
            try: os.unlink(concat_out)
            except: pass
            send(peer_id, f"❌ Ошибка склейки{part_label}.", keyboard=keyboards.make_main_menu())
            continue

        size_mb = os.path.getsize(concat_out) / (1024 * 1024)
        send_video_status(peer_id, 0, quality, "uploading",
                          f"{ep_range}  •  {size_mb:.0f} МБ{part_label}")

        vk_title = f"{title} — {ep_range} [{voice_label}]"
        result = storage.upload_local_file_to_vk(vk_title, concat_out)

        try: os.unlink(concat_out)
        except: pass

        if not result:
            send(peer_id, f"❌ Не удалось загрузить в VK{part_label}.",
                 keyboard=keyboards.make_main_menu())
            continue

        send_video_status(peer_id, 0, quality, "sending", ep_range)
        storage.forward_video(vk, result["owner_id"], result["video_id"], peer_id)
        videos_sent += 1

    # ── Шаг 4: очищаем временные файлы ─────────────────────────
    for _, path in downloaded:
        try: os.unlink(path)
        except: pass

    delete_status_messages(peer_id)

    if videos_sent == 0:
        send(peer_id, "❌ Ни одно видео не удалось отправить.", keyboard=keyboards.make_main_menu())
        return

    total_ep_count = len(downloaded)
    caption_parts = (f" в {videos_sent} частях" if videos_sent > 1 else "")
    send(peer_id,
         f"✅ {title}\n"
         f"📦 {total_ep_count} серий{caption_parts} — в каждом видео встроены тайм-коды глав!\n"
         f"📌 Открой видео → нажми на шкалу → появятся главы «Серия 1», «Серия 2»...",
         keyboard=keyboards.make_main_menu())
    log.info(f"SEASON DL DONE | {title} | {total_ep_count} eps | {videos_sent} videos")


def handle_recommendations(peer_id: int):
    send_typing(peer_id)
    send(peer_id, "⏳ Подбираю рекомендации...", keyboard=keyboards.make_empty_keyboard())
    recs = recommender.get_recommendations(peer_id)
    if not recs:
        send(peer_id, "😔 Пока нет данных. Посмотри что-нибудь и попробуй снова.",
             keyboard=keyboards.make_main_menu())
        return
    formatted = [
        {
            "shikimori_id": r.get("shikimori_id") or r.get("id"),
            "title": r.get("title", "—"),
            "original_title": r.get("original_title", ""),
            "rating": r.get("rating", ""),
            "description": r.get("description", ""),
            "genres": r.get("genres", []),
            "image": r.get("image") or r.get("poster_url", ""),
            "poster_url": r.get("poster_url") or r.get("image", ""),
            "year": r.get("year", ""),
        }
        for r in recs[:20]
    ]
    set_session(peer_id, {"step": "choose_anime", "results": formatted, "view": "popular"})
    send_results_list(peer_id, formatted, page=0, title="🔥 Рекомендации")


# ============================================================
# ПОЛЕЗНЫЕ КОМАНДЫ
# ============================================================

def handle_my_stats(peer_id: int):
    """Личная статистика пользователя."""
    watched = get_watched(peer_id)
    subs = get_user_subscriptions(peer_id)
    favs = get_favorites(peer_id)
    continue_list = get_continue_watching(peer_id)

    genres_count: dict[str, int] = {}
    total_rating = 0
    rated_count = 0
    for w in watched:
        for g in (w.get("genres") or []):
            genres_count[g] = genres_count.get(g, 0) + 1
        if w.get("rating"):
            try:
                total_rating += float(w["rating"])
                rated_count += 1
            except Exception:
                pass

    top_genres = sorted(genres_count.items(), key=lambda x: -x[1])[:3]
    avg_rating = total_rating / rated_count if rated_count else 0

    lines = [
        "📊 Твоя статистика\n",
        f"👁 Просмотрено тайтлов:  {len(watched)}",
        f"❤️ В избранном:          {len(favs)}",
        f"🔔 Активных подписок:    {sum(1 for s in subs if not s['paused'])}",
        f"📺 В продолжении:        {len(continue_list)}",
    ]
    if avg_rating > 0:
        lines.append(f"⭐ Средняя оценка:       {avg_rating:.1f}/10")
    if top_genres:
        lines.append(f"🏷 Любимые жанры:       {', '.join(g for g, _ in top_genres)}")

    send(peer_id, "\n".join(lines), keyboard=keyboards.make_main_menu())


def handle_top_command(peer_id: int):
    """Топ популярных аниме среди всех пользователей."""
    from db import get_connection
    con = get_connection()
    cur = con.execute(
        """
        SELECT title, COUNT(*) as cnt, AVG(rating) as avg_r
        FROM watched
        WHERE title != ''
        GROUP BY title
        ORDER BY cnt DESC, avg_r DESC
        LIMIT 15
        """
    )
    rows = cur.fetchall()
    if not rows:
        send(peer_id, "Пока нет данных для топа.", keyboard=keyboards.make_main_menu())
        return

    lines = ["🏆 Топ-15 самых популярных аниме\n"]
    medals = ["🥇", "🥈", "🥉"]
    for i, row in enumerate(rows, 1):
        medal = medals[i - 1] if i <= 3 else f"{i}."
        title = row["title"]
        cnt = row["cnt"]
        avg_r = row["avg_r"]
        rating_str = f" ⭐{avg_r:.1f}" if avg_r else ""
        lines.append(f"{medal} {title} — {cnt} чел.{rating_str}")

    send(peer_id, "\n".join(lines), keyboard=keyboards.make_main_menu())


def handle_last_command(peer_id: int):
    """Быстро продолжить последнее просматриваемое."""
    items = get_continue_watching(peer_id, limit=1)
    if not items:
        send(peer_id, "📺 Нечего продолжать. Найди аниме через поиск!",
             keyboard=keyboards.make_main_menu())
        return
    item = items[0]
    next_ep = item.get("next_episode", 1)
    title = item.get("title", "Аниме")

    selected_voice = {
        "translation_id": item.get("translation_id", "0"),
        "label": item.get("voice_label", "Озвучка"),
        "episodes_count": item.get("total_episodes", 0),
    }
    sess = {
        "step": "choose_episode",
        "anime": item,
        "selected_voice": selected_voice,
        "selected_quality": item.get("quality", 720),
        "total_episodes": item.get("total_episodes", 0),
        "shikimori_id": item.get("shikimori_id"),
        "genres": item.get("genres", []),
        "title": title,
        "episodes_page": 0,
        "current_episode": next_ep,
    }
    set_session(peer_id, sess)
    send_video_status(peer_id, next_ep, item.get("quality", 720), "searching",
                      f"Продолжаю «{title}»")
    video_executor.submit(handle_episode_selected, peer_id, next_ep, sess)


# ============================================================
# АДМИН-КОМАНДЫ
# ============================================================

def _fmt_traffic(mb: float) -> str:
    if mb >= 1024:
        return f"{mb / 1024:.1f} GB"
    return f"{mb:.0f} MB"


def handle_admin_stats(peer_id: int):
    try:
        s = get_bot_stats()
        text = (
            "📊 Статистика AniLink\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"👥 Всего пользователей:  {s['total_users']}\n"
            f"🆕 Новых за 24 ч:        {s['new_users_24h']}\n"
            f"🆕 Новых за 7 дней:      {s['new_users_7d']}\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"📥 Всего скачиваний:     {s['total_downloads']}\n"
            f"⚡ Из кеша выдач:        {s['cache_hits']}\n"
            f"💾 Видео в кеше:         {s['cache_size']} шт.\n"
            f"👁 Всего просмотров:     {s['total_watched']}\n"
            f"🔔 Активных подписок:    {s['active_subscriptions']}\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"📡 Суммарный трафик:     {_fmt_traffic(s['total_traffic_mb'])}\n"
            f"⬇️  Мин. скорость:        {s['min_speed_mbps']:.2f} MB/s\n"
            f"⬇️  Макс. скорость:       {s['max_speed_mbps']:.2f} MB/s\n"
            f"⬇️  Средняя скорость:     {s['avg_speed_mbps']:.2f} MB/s\n"
        )
        send(peer_id, text, keyboard=keyboards.make_admin_keyboard())
    except Exception as e:
        log.exception(f"Admin stats error: {e}")
        send(peer_id, f"❌ Ошибка: {e}", keyboard=keyboards.make_admin_keyboard())


def handle_admin_traffic(peer_id: int):
    try:
        s = get_bot_stats()
        total_req = s["total_downloads"] + s["cache_hits"]
        cache_ratio = s["cache_hits"] / total_req * 100 if total_req > 0 else 0
        text = (
            "📡 Трафик и скорости\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"📦 Скачано суммарно:  {_fmt_traffic(s['total_traffic_mb'])}\n"
            f"⚡ Экономия (кеш):   {cache_ratio:.1f}%\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "🚀 Скорости загрузки:\n"
            f"   Минимум:  {s['min_speed_mbps']:.2f} MB/s\n"
            f"   Максимум: {s['max_speed_mbps']:.2f} MB/s\n"
            f"   Среднее:  {s['avg_speed_mbps']:.2f} MB/s\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"💾 Видео в кеше:     {s['cache_size']} шт.\n"
        )
        send(peer_id, text, keyboard=keyboards.make_admin_keyboard())
    except Exception as e:
        send(peer_id, f"❌ Ошибка: {e}", keyboard=keyboards.make_admin_keyboard())


def handle_admin_users(peer_id: int):
    try:
        s = get_bot_stats()
        admins = get_all_admins()
        text = (
            "👥 Пользователи\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"Всего:          {s['total_users']}\n"
            f"Новых 24ч:      {s['new_users_24h']}\n"
            f"Новых 7 дней:   {s['new_users_7d']}\n"
            f"🔔 Подписок:    {s['active_subscriptions']}\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"🛡 Администраторов: {len(admins)}\n"
            + (f"IDs: {', '.join(str(a) for a in admins)}" if admins else "")
        )
        send(peer_id, text, keyboard=keyboards.make_admin_keyboard())
    except Exception as e:
        send(peer_id, f"❌ Ошибка: {e}", keyboard=keyboards.make_admin_keyboard())


def handle_admin_cache_info(peer_id: int):
    try:
        s = get_bot_stats()
        text = (
            "💾 Информация о кеше\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"Видео в кеше:      {s['cache_size']} шт.\n"
            f"Выдач из кеша:     {s['cache_hits']}\n"
            f"Прямых скачиваний: {s['total_downloads']}\n"
        )
        send(peer_id, text, keyboard=keyboards.make_admin_keyboard())
    except Exception as e:
        send(peer_id, f"❌ Ошибка: {e}", keyboard=keyboards.make_admin_keyboard())


def handle_admin_clear_cache(peer_id: int):
    try:
        from db import get_connection
        con = get_connection()
        cur = con.execute("SELECT COUNT(*) as c FROM video_cache")
        count = cur.fetchone()["c"] or 0
        con.execute("DELETE FROM video_cache")
        con.commit()
        send(peer_id, f"🗑 Кеш очищен! Удалено записей: {count}",
             keyboard=keyboards.make_admin_keyboard())
        log.info(f"Admin {peer_id}: cleared cache ({count} records)")
    except Exception as e:
        send(peer_id, f"❌ Ошибка очистки: {e}", keyboard=keyboards.make_admin_keyboard())


def handle_admin_subs(peer_id: int):
    subs = get_all_active_subscriptions()
    from db import get_connection
    con = get_connection()
    cur = con.execute("SELECT COUNT(*) as c FROM anime_subscriptions")
    total = cur.fetchone()["c"] or 0
    cur = con.execute("SELECT COUNT(*) as c FROM anime_subscriptions WHERE paused=0")
    active = cur.fetchone()["c"] or 0
    cur = con.execute("SELECT COUNT(DISTINCT user_id) as c FROM anime_subscriptions")
    users_with_subs = cur.fetchone()["c"] or 0
    cur = con.execute("SELECT COUNT(*) as c FROM notification_log")
    notif_sent = cur.fetchone()["c"] or 0

    text = (
        "🔔 Подписки\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"Всего подписок:        {total}\n"
        f"Активных:              {active}\n"
        f"Пользователей с субс:  {users_with_subs}\n"
        f"Уведомлений отправлено: {notif_sent}\n"
    )
    send(peer_id, text, keyboard=keyboards.make_admin_keyboard())


def handle_admin_broadcast(peer_id: int, message: str):
    users = get_all_user_ids()
    if not users:
        send(peer_id, "Нет пользователей.", keyboard=keyboards.make_admin_keyboard())
        return

    send(peer_id, f"📢 Начинаю рассылку {len(users)} пользователям...",
         keyboard=keyboards.make_admin_keyboard())

    success = 0
    failed = 0
    for uid in users:
        if uid == peer_id:
            continue
        try:
            send(uid, f"📢 Сообщение от администратора:\n\n{message}")
            success += 1
            time.sleep(0.05)
        except Exception:
            failed += 1

    send(peer_id, f"✅ Рассылка завершена!\nОтправлено: {success}\nОшибок: {failed}",
         keyboard=keyboards.make_admin_keyboard())
    log.info(f"Broadcast by {peer_id}: {success} ok, {failed} failed")


def handle_admin_del_admin(peer_id: int, text: str):
    parts = text.strip().split()
    if len(parts) < 2 or not parts[1].isdigit():
        send(peer_id, "Использование: !деладмин [user_id]",
             keyboard=keyboards.make_admin_keyboard())
        return
    target = int(parts[1])
    remove_admin(target)
    send(peer_id, f"🛡 Пользователь {target} разжалован.",
         keyboard=keyboards.make_admin_keyboard())


# ============================================================
# РОУТЕР
# ============================================================

def route(peer_id: int, text: str, payload: dict):
    text_lower = text.lower().strip()
    action = (payload or {}).get("action")

    public_actions = {"open_help", "check_subscribe"}
    public_texts   = {"!помощь", "!help", "помощь", "start", "/start", "начать"}

    # ── Получение прав администратора ──────────────────────────
    if text.strip() == f"!код {config.ADMIN_CODE}":
        if is_admin(peer_id):
            send(peer_id, "🛡 Ты уже администратор!", keyboard=keyboards.make_admin_keyboard())
        else:
            add_admin(peer_id)
            send(peer_id,
                 "🛡 Добро пожаловать в панель администратора!\n\n"
                 "Команды:\n"
                 "!стат — статистика  •  !трафик — скорости\n"
                 "!юзеры — пользователи  •  !кеш — кеш\n"
                 "!рассылка [текст] — отправить всем\n"
                 "!чисткеш — очистить кеш\n"
                 "!деладмин [id] — разжаловать\n"
                 "!топ — топ аниме по боту\n"
                 "!субс — статистика подписок",
                 keyboard=keyboards.make_admin_keyboard())
            log.info(f"New admin: {peer_id}")
        return

    # ── Команды администратора ─────────────────────────────────
    if is_admin(peer_id):
        if text_lower in ("!стат", "!статистика", "!stat", "!админ") or action == "admin_stats":
            handle_admin_stats(peer_id); return
        if text_lower in ("!трафик", "!traffic") or action == "admin_traffic":
            handle_admin_traffic(peer_id); return
        if text_lower in ("!юзеры", "!users", "!пользователи") or action == "admin_users":
            handle_admin_users(peer_id); return
        if text_lower in ("!кеш", "!cache") or action == "admin_cache":
            handle_admin_cache_info(peer_id); return
        if text_lower in ("!чисткеш", "!clearcache") or action == "admin_clear_cache":
            handle_admin_clear_cache(peer_id); return
        if text_lower in ("!субс", "!subs") or action == "admin_subs":
            handle_admin_subs(peer_id); return
        if text_lower.startswith("!рассылка ") or action == "admin_broadcast_prompt":
            if action == "admin_broadcast_prompt":
                session = get_session(peer_id)
                session["step"] = "admin_broadcast"
                set_session(peer_id, session)
                send(peer_id, "📢 Введи текст для рассылки:", keyboard=keyboards.make_empty_keyboard())
                return
            msg = text.strip()[len("!рассылка "):].strip()
            if msg:
                video_executor.submit(handle_admin_broadcast, peer_id, msg)
                send(peer_id, "📢 Рассылка запущена в фоне...", keyboard=keyboards.make_admin_keyboard())
            else:
                send(peer_id, "Укажи текст: !рассылка Привет!", keyboard=keyboards.make_admin_keyboard())
            return
        if text_lower.startswith("!деладмин"):
            handle_admin_del_admin(peer_id, text_lower); return
        if text_lower in ("!админы", "!admins"):
            admins = get_all_admins()
            send(peer_id, f"🛡 Администраторы ({len(admins)}):\n" + "\n".join(str(a) for a in admins),
                 keyboard=keyboards.make_admin_keyboard())
            return

        # Если в режиме ввода рассылки
        session_pre = get_session(peer_id)
        if session_pre.get("step") == "admin_broadcast" and text.strip():
            clear_session(peer_id)
            video_executor.submit(handle_admin_broadcast, peer_id, text.strip())
            send(peer_id, "📢 Рассылка запущена!", keyboard=keyboards.make_admin_keyboard())
            return

    # ── Проверка подписки на архив ─────────────────────────────
    if action not in public_actions and text_lower not in public_texts:
        if not cached_check_subscription(peer_id):
            send_subscription_required(peer_id)
            return

    session = get_session(peer_id)
    step = session.get("step")

    # ── Полезные быстрые команды ───────────────────────────────
    if text_lower in ("!моя", "!мистат", "!mystats"):
        handle_my_stats(peer_id); return
    if text_lower in ("!топ", "!top"):
        handle_top_command(peer_id); return
    if text_lower in ("!последнее", "!last", "!продолжить"):
        handle_last_command(peer_id); return
    if text_lower in ("!история", "!history"):
        handle_open_history(peer_id); return
    if text_lower in ("!подписки", "!subs"):
        handle_open_subscriptions(peer_id); return

    # ── Главное меню ──────────────────────────────────────────
    if action == "open_menu":
        handle_open_menu(peer_id); return
    if action == "menu_search":
        send(peer_id, "🔍 Напиши название аниме:", keyboard=keyboards.make_main_menu()); return
    if action == "open_popular":
        handle_open_popular(peer_id); return
    if action == "open_favorites":
        handle_open_favorites(peer_id); return
    if action == "open_continue":
        handle_open_continue(peer_id); return
    if action == "open_random":
        handle_open_random(peer_id); return
    if action == "open_help":
        send_help(peer_id); return
    if action == "open_history":
        handle_open_history(peer_id); return
    if action == "open_subscriptions":
        handle_open_subscriptions(peer_id); return
    if action == "clear_history":
        handle_clear_history(peer_id); return

    # ── Подписка на архив ─────────────────────────────────────
    if action == "check_subscribe":
        if cached_check_subscription(peer_id, force_refresh=True):
            send(peer_id, "✅ Подписка подтверждена! Добро пожаловать 🎌",
                 keyboard=keyboards.make_main_menu())
            clear_session(peer_id)
        else:
            send(peer_id,
                 "❌ Подписка не найдена.\nПодожди 30 сек после вступления и нажми снова.",
                 keyboard=json.dumps({
                     "inline": True,
                     "buttons": [[{"action": {"type": "callback", "label": "🔄 Проверить снова",
                                              "payload": json.dumps({"action": "check_subscribe"})},
                                   "color": "primary"}]],
                 }))
        return

    # ── Отмена ───────────────────────────────────────────────
    if action == "cancel":
        clear_session(peer_id)
        send(peer_id, "Отменено.", keyboard=keyboards.make_main_menu()); return

    # ── Карусель ─────────────────────────────────────────────
    if action == "select_anime":
        handle_anime_selected(peer_id, payload["idx"], session); return
    if action == "toggle_favorite":
        handle_toggle_favorite(peer_id, payload, session); return
    if action == "continue_watch":
        handle_continue_watch(peer_id, payload, session); return
    if action == "anime_page":
        page = payload.get("page", 0)
        session["anime_page"] = page
        set_session(peer_id, session)
        send_search_results(peer_id, session.get("results", []), page); return

    # ── Озвучки ──────────────────────────────────────────────
    if action == "select_voice":
        handle_voice_selected(peer_id, payload["idx"], session); return
    if action == "voices_page":
        page = payload.get("page", 0)
        session["voices_page"] = page
        set_session(peer_id, session)
        send_voices(peer_id, session.get("anime", {}), session.get("voices", []), page); return

    # ── Подписки на тайтлы ───────────────────────────────────
    if action == "toggle_subscription":
        handle_toggle_subscription(peer_id, session); return
    if action == "open_subscriptions":
        handle_open_subscriptions(peer_id); return
    if action == "sub_manage":
        handle_sub_manage(peer_id, payload.get("idx", 0), session); return
    if action == "sub_toggle_pause":
        handle_sub_toggle_pause(peer_id, payload); return
    if action == "sub_delete":
        handle_sub_delete(peer_id, payload); return
    if action == "unsub_all":
        handle_unsub_all(peer_id); return
    if action == "notify_watch":
        handle_notify_watch(peer_id, payload); return

    # ── Серии ────────────────────────────────────────────────
    if action == "select_episode":
        ep = payload["ep"]
        send_video_status(peer_id, ep, session.get("selected_quality", 720), "searching",
                          "Запускаю загрузку...")
        video_executor.submit(handle_episode_selected, peer_id, ep, session); return

    if action == "episodes_page":
        page = payload.get("page", 0)
        session.update({"episodes_page": page, "step": "choose_episode"})
        set_session(peer_id, session)
        total = session.get("total_episodes") or 1
        voice = session.get("selected_voice", {})
        send_episode_selection(peer_id, total, voice.get("label", "—"),
                               session.get("selected_quality", 720), page); return

    if action == "type_episode":
        session["step"] = "type_episode"
        set_session(peer_id, session)
        send(peer_id, "✏️ Напиши номер серии:", keyboard=keyboards.make_empty_keyboard()); return

    if step == "type_episode" and text.strip().isdigit():
        ep = int(text.strip())
        send_video_status(peer_id, ep, session.get("selected_quality", 720), "searching")
        video_executor.submit(handle_episode_selected, peer_id, ep, session); return

    # ── Ничего не делать (заглушка) ───────────────────────────
    if action == "noop":
        return

    # ── Скачать сезон ─────────────────────────────────────────
    if action == "season_download_confirm":
        total = int(payload.get("total") or session.get("total_episodes") or 1)
        voice = session.get("selected_voice", {})
        quality = session.get("selected_quality", 720)
        send(peer_id,
             f"📦 Скачать весь сезон?\n\n"
             f"🎙 Озвучка: {voice.get('label', '—')}\n"
             f"⚙️ Качество: {quality}p\n"
             f"📺 Серий: {total}\n\n"
             f"⚠️ Это займёт много времени — примерно {total * 5}–{total * 10} минут.\n"
             f"Сезон > 1.7 ГБ будет разделён на части автоматически.\n\n"
             f"Выбери диапазон серий:",
             keyboard=keyboards.make_season_confirm_keyboard(total, 1, total))
        return

    if action == "season_download":
        ep_from = int(payload.get("from") or 1)
        ep_to   = int(payload.get("to") or session.get("total_episodes") or 1)
        send_video_status(peer_id, 0, session.get("selected_quality", 720),
                          "searching", f"Начинаю загрузку серий {ep_from}–{ep_to}...")
        video_executor.submit(handle_season_download, peer_id, ep_from, ep_to, session)
        return

    # ── Качество ─────────────────────────────────────────────
    if action == "select_quality":
        handle_quality_selection(peer_id, session); return
    if action == "set_quality":
        q = payload.get("quality")
        if q:
            handle_set_quality(peer_id, int(q), session)
        return  # всегда return — не падать в меню

    # ── Навигация ─────────────────────────────────────────────
    if action == "back_to_episodes":
        session["step"] = "choose_episode"
        set_session(peer_id, session)
        total = session.get("total_episodes") or 1
        voice = session.get("selected_voice", {})
        send_episode_selection(peer_id, total, voice.get("label", "—"),
                               session.get("selected_quality", 720),
                               session.get("episodes_page", 0)); return

    if action == "back_to_voices":
        session["step"] = "choose_voice"
        set_session(peer_id, session)
        send_voices(peer_id, session.get("anime", {}), session.get("voices", []),
                    session.get("voices_page", 0)); return

    if action == "back_to_search":
        session["step"] = "choose_anime"
        set_session(peer_id, session)
        results = session.get("results", [])
        page = session.get("anime_page", 0)
        if results:
            send_search_results(peer_id, results, page)
        else:
            send_main_menu(peer_id)
        return

    # ── Оценка ───────────────────────────────────────────────
    if action == "rate":
        score = payload.get("score")
        sid = payload.get("sid")
        if score and sid:
            set_rating(peer_id, sid, float(score))
            send(peer_id, f"⭐ Оценка {score}/10 сохранена!", keyboard=keyboards.make_main_menu())
        clear_session(peer_id); return

    # ── Текстовые команды ─────────────────────────────────────
    if text_lower.startswith(config.CMD_SEARCH):
        q = text[len(config.CMD_SEARCH):].strip()
        if not q:
            send(peer_id, "Напиши название: !аниме Наруто", keyboard=keyboards.make_main_menu())
            return
        handle_search(peer_id, q); return

    if text_lower.startswith(config.CMD_GENRE) and "#" in text_lower:
        handle_genre_search(peer_id, text_lower); return

    if text_lower in ("!рекомендации", "!рек", "!rec"):
        handle_recommendations(peer_id); return

    if text_lower in public_texts:
        send_help(peer_id); return

    if text.strip() and len(text.strip()) >= 2:
        handle_search(peer_id, text.strip()); return

    send_main_menu(peer_id)


# ============================================================
# БЕЗОПАСНАЯ ОБЁРТКА
# ============================================================

def _safe_route(user_id: int, text: str, payload: dict,
                event_id: str = None, peer_id_cb: int = None):
    user_lock = _get_user_lock(user_id)
    if not user_lock.acquire(blocking=False):
        log.warning(f"SKIP (busy) | user={user_id}")
        if event_id:
            answer_event(event_id, user_id, peer_id_cb or user_id, "⏳ Подожди...")
        return
    try:
        try:
            touch_user(user_id)
        except Exception:
            pass
        route(user_id, text, payload)
    except Exception as e:
        log.exception(f"ROUTE ERROR | user={user_id} | {e}")
        try:
            send(user_id, "⚠️ Ошибка. Попробуй ещё раз.", keyboard=keyboards.make_empty_keyboard())
        except Exception:
            pass
    finally:
        user_lock.release()


# ============================================================
# SNACKBAR
# ============================================================

_SNACKBAR: dict[str, str] = {
    "select_anime":           "🎬 Открываю...",
    "select_voice":           "🎙 Выбираю озвучку...",
    "select_episode":         "⏳ Запускаю загрузку...",
    "toggle_favorite":        "❤️ Обновляю избранное...",
    "toggle_subscription":    "🔔 Обновляю подписку...",
    "continue_watch":         "▶ Продолжаю просмотр...",
    "open_popular":           "🔥 Загружаю...",
    "open_favorites":         "❤️ Открываю избранное...",
    "open_continue":          "📺 Открываю...",
    "open_random":            "🎲 Случайный тайтл...",
    "open_menu":              "🏠 Меню...",
    "open_help":              "📖 Открываю помощь...",
    "open_history":           "📜 Загружаю историю...",
    "open_subscriptions":     "🔔 Загружаю подписки...",
    "back_to_search":         "🔙 Назад...",
    "back_to_voices":         "🎙 К озвучкам...",
    "back_to_episodes":       "📋 К сериям...",
    "set_quality":            "⚙️ Меняю качество...",
    "select_quality":         "⚙️ Качество...",
    "rate":                   "⭐ Сохраняю оценку...",
    "cancel":                 "✖️ Отменяю...",
    "check_subscribe":        "🔍 Проверяю подписку...",
    "anime_page":             "📄 Загружаю страницу...",
    "voices_page":            "📄 Загружаю страницу...",
    "episodes_page":          "📄 Загружаю страницу...",
    "type_episode":           "✏️ Введи номер серии",
    "admin_stats":            "📊 Загружаю статистику...",
    "admin_traffic":          "📡 Загружаю трафик...",
    "admin_users":            "👥 Загружаю пользователей...",
    "admin_cache":            "💾 Загружаю кеш...",
    "admin_subs":             "🔔 Загружаю подписки...",
    "admin_clear_cache":      "🗑 Очищаю кеш...",
    "admin_broadcast_prompt": "📢 Открываю рассылку...",
    "sub_manage":             "⚙️ Управление подпиской...",
    "sub_toggle_pause":       "⏸ Переключаю паузу...",
    "sub_delete":             "🗑 Отписываюсь...",
    "unsub_all":              "🗑 Отписываюсь от всех...",
    "notify_watch":           "▶ Запускаю серию...",
    "clear_history":          "🗑 Очищаю историю...",
}


# ============================================================
# ЗАПУСК
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("   🤖 ANILINK v3 запущен")
    print(f"   Группа:           {config.GROUP_ID}")
    print(f"   Архив:            {config.STORAGE_GROUP_ID}")
    print(f"   Route workers:    {ROUTE_WORKERS}")
    print(f"   Video workers:    {VIDEO_WORKERS}")
    print(f"   Код администратора: !код {config.ADMIN_CODE}")
    print("=" * 60)

    # ── Запускаем фоновый нотификатор ─────────────────────────
    notifier = notifier_mod.NewEpisodeNotifier(
        vk_api=vk,
        send_fn=send,
        parser=anime_parser,
        keyboards_mod=keyboards,
        db_mod=__import__("db"),
    )
    notifier.start()

    for event in longpoll.listen():

        if event.type == VkBotEventType.MESSAGE_NEW:
            obj = event.object
            msg = obj.get("message", obj)
            from_id = msg.get("from_id")
            peer_id = msg.get("peer_id") or from_id

            if not from_id or from_id < 0:
                continue

            text = msg.get("text", "")
            try:
                raw = msg.get("payload", "")
                payload = json.loads(raw) if raw else {}
            except Exception:
                payload = {}

            log.info(f"MSG | user={from_id} text={text[:40]!r}")
            route_executor.submit(_safe_route, from_id, text, payload)

        elif event.type == VkBotEventType.MESSAGE_EVENT:
            obj = event.object
            user_id  = obj.get("user_id")
            peer_id  = obj.get("peer_id")
            event_id = obj.get("event_id")
            payload  = obj.get("payload") or {}

            if not user_id:
                continue

            action = payload.get("action", "")
            log.info(f"CB | user={user_id} action={action!r}")

            snackbar_text = _SNACKBAR.get(action, "⏳ Загружаю...")
            answer_event(event_id, user_id, peer_id, snackbar_text)

            route_executor.submit(_safe_route, user_id, "", payload,
                                  event_id=event_id, peer_id_cb=peer_id)
