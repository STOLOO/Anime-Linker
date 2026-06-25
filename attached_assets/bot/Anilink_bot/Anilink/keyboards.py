"""
keyboards.py — все клавиатуры AniLink-бота

Цветовая система VK:
  primary   = синий   — главные действия (смотреть, перейти)
  positive  = зелёный — позитивные/прогрессивные (следующая, подписаться, 1080p)
  negative  = красный — деструктивные/отмена (отписаться, удалить, -)
  secondary = серый   — вспомогательные (назад, меню, история)
"""

import json


def _payload(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False)


def _btn(label: str, payload: dict, color: str = "secondary") -> dict:
    """Обычная (text) кнопка — уходит в основную клавиатуру."""
    return {
        "action": {"type": "text", "label": label, "payload": _payload(payload)},
        "color": color,
    }


def _cb(label: str, payload: dict, color: str = "secondary") -> dict:
    """Callback-кнопка — ответ без нового сообщения (inline и обычные меню)."""
    return {
        "action": {"type": "callback", "label": label, "payload": _payload(payload)},
        "color": color,
    }


def _kb(buttons: list[list], inline: bool = False) -> str:
    return json.dumps({"inline": inline, "buttons": buttons}, ensure_ascii=False)


def make_empty_keyboard() -> str:
    return json.dumps({"inline": False, "buttons": []})


# ══════════════════════════════════════════════════════════════════
# ГЛАВНОЕ МЕНЮ
# ══════════════════════════════════════════════════════════════════

def make_main_menu() -> str:
    """
    Компактное меню 2×4.
    Синий = основные действия  Зелёный = рекомендации
    """
    return _kb([
        [
            _btn("🔍 Поиск",         {"action": "menu_search"},        "primary"),
            _btn("🎯 Рекомендации",  {"action": "open_popular"},       "positive"),
        ],
        [
            _btn("📺 Продолжить",    {"action": "open_continue"},      "primary"),
            _btn("❤️ Избранное",     {"action": "open_favorites"},     "negative"),
        ],
        [
            _btn("🔔 Подписки",      {"action": "open_subscriptions"}, "positive"),
            _btn("🎲 Случайное",     {"action": "open_random"},        "primary"),
        ],
        [
            _btn("📜 История",       {"action": "open_history"},       "secondary"),
            _btn("📖 Помощь",        {"action": "open_help"},          "secondary"),
        ],
    ])


def make_home_keyboard() -> str:
    return make_main_menu()


# ══════════════════════════════════════════════════════════════════
# КАРУСЕЛЬ — список аниме
# ══════════════════════════════════════════════════════════════════

def make_anime_carousel(
    results: list,
    page: int = 0,
    primary_label: str = "▶ Смотреть",
    secondary_label: str = "❤️ В избранное",
    primary_action: str = "select_anime",
    secondary_action: str = "toggle_favorite",
) -> dict:
    page_results = results[page * 10:(page + 1) * 10]
    items = []

    for i, anime in enumerate(page_results):
        real_idx = page * 10 + i
        title  = anime.get("title", "—")
        rating = anime.get("rating", "")
        year   = anime.get("year", "")
        genres = anime.get("genres", [])

        meta = []
        if year:   meta.append(str(year))
        if rating:
            try:   meta.append(f"⭐ {float(rating):.1f}")
            except Exception: meta.append(str(rating))
        if genres: meta.append(", ".join(genres[:2]))
        if not meta: meta.append("Аниме")

        desc_text     = " · ".join(meta)
        display_title = title[:50] + "…" if len(title) > 50 else title

        card_buttons = [
            {"action": {"type": "callback", "label": primary_label,
                        "payload": _payload({"action": primary_action, "idx": real_idx})}}
        ]
        if secondary_action:
            card_buttons.append(
                {"action": {"type": "callback", "label": secondary_label,
                            "payload": _payload({"action": secondary_action, "idx": real_idx})}}
            )

        items.append({
            "title":       display_title,
            "description": desc_text,
            "buttons":     card_buttons,
        })

    nav = []
    if page > 0:
        nav.append(_btn(f"◀ Стр. {page}", {"action": "anime_page", "page": page - 1}, "secondary"))
    if (page + 1) * 10 < len(results):
        nav.append(_btn(f"Стр. {page + 2} ▶", {"action": "anime_page", "page": page + 1}, "primary"))
    nav.append(_btn("🏠 Меню", {"action": "open_menu"}, "secondary"))

    return {
        "template": json.dumps({"type": "carousel", "elements": items}, ensure_ascii=False),
        "keyboard": _kb([nav]),
    }


# ══════════════════════════════════════════════════════════════════
# ОЗВУЧКИ
# ══════════════════════════════════════════════════════════════════

def make_voices_keyboard(voices: list, page: int = 0,
                          favorite: bool = False, subscribed: bool = False) -> str:
    PAGE_SIZE = 8
    page_voices = voices[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    buttons = []

    row = []
    for i, v in enumerate(page_voices):
        real_idx = page * PAGE_SIZE + i
        label    = v.get("label", "—")
        ep_count = v.get("episodes_count", "")
        max_q    = int(v.get("max_quality") or 720)

        # Качество только через цвет кнопки (не emoji — они рендерятся как radio-circle VK)
        # positive (зелёный) = 1080p  |  primary (синий) = 720p
        color = "positive" if max_q >= 1080 else "primary"

        # Лейбл: название студии + кол-во серий
        ep_str = f" · {ep_count} сер." if ep_count and str(ep_count) not in ("?", "0", "") else ""
        # Обрезаем название студии так, чтобы весь текст влезал в кнопку (~30 символов)
        max_label = 28 - len(ep_str)
        short_label = label[:max_label] + ("…" if len(label) > max_label else "")
        text = f"{short_label}{ep_str}"

        row.append(_cb(text, {"action": "select_voice", "idx": real_idx}, color))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    nav = []
    if page > 0:
        nav.append(_cb("◀ Назад", {"action": "voices_page", "page": page - 1}, "secondary"))
    if (page + 1) * PAGE_SIZE < len(voices):
        nav.append(_cb("Ещё ▶", {"action": "voices_page", "page": page + 1}, "primary"))
    if nav:
        buttons.append(nav)

    buttons.append([
        _cb("🔙 Результаты", {"action": "back_to_search"}, "secondary"),
        _cb("🏠 Меню",       {"action": "open_menu"},       "secondary"),
    ])

    fav_label = "💔 Убрать" if favorite else "❤️ В избранное"
    sub_label = "🔕 Отписаться" if subscribed else "🔔 Подписаться"

    buttons.append([
        _cb(fav_label, {"action": "toggle_favorite"},     "negative" if favorite else "secondary"),
        _cb(sub_label, {"action": "toggle_subscription"}, "negative" if subscribed else "positive"),
    ])
    # Подсказка через цвет кнопок (без отдельной строки-легенды)
    # Зелёный = 1080p, Синий = 720p

    return _kb(buttons)


# ══════════════════════════════════════════════════════════════════
# ВЫБОР СЕРИИ
# ══════════════════════════════════════════════════════════════════

def make_episodes_keyboard(total_episodes: int, voice_label: str,
                            page: int = 0) -> str:
    PAGE_SIZE = 12
    start = page * PAGE_SIZE + 1
    end   = min(start + PAGE_SIZE - 1, total_episodes)

    buttons = []
    row = []
    for ep in range(start, end + 1):
        row.append(_cb(str(ep), {"action": "select_episode", "ep": ep}, "primary"))
        if len(row) == 4:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    nav = []
    if page > 0:
        prev_end = page * PAGE_SIZE
        nav.append(_cb(f"◀ {(page-1)*PAGE_SIZE+1}–{prev_end}",
                       {"action": "episodes_page", "page": page - 1}, "secondary"))
    if end < total_episodes:
        next_start = end + 1
        next_end   = min((page + 2) * PAGE_SIZE, total_episodes)
        nav.append(_cb(f"{next_start}–{next_end} ▶",
                       {"action": "episodes_page", "page": page + 1}, "positive"))
    if nav:
        buttons.append(nav)

    if total_episodes > PAGE_SIZE:
        buttons.append([_cb("🔢 Ввести номер серии", {"action": "type_episode"}, "secondary")])

    # Кнопка скачать весь сезон (показываем только если известно кол-во серий)
    if total_episodes > 1:
        buttons.append([
            _cb(f"📦 Скачать весь сезон ({total_episodes} сер.)",
                {"action": "season_download_confirm", "total": total_episodes},
                "positive"),
        ])

    buttons.append([
        _cb("⚙️ Качество", {"action": "select_quality"},  "secondary"),
        _cb("🎙 Озвучка",  {"action": "back_to_voices"},  "secondary"),
        _cb("🏠 Меню",     {"action": "open_menu"},        "secondary"),
    ])

    return _kb(buttons)


def make_season_confirm_keyboard(total: int, ep_from: int, ep_to: int) -> str:
    """Клавиатура подтверждения загрузки сезона с выбором диапазона."""
    buttons = []

    # Кнопки диапазонов (по 12 серий каждый)
    BATCH = 12
    ranges = []
    s = 1
    while s <= total:
        e = min(s + BATCH - 1, total)
        ranges.append((s, e))
        s = e + 1

    if len(ranges) == 1:
        # Один диапазон — сразу предлагаем всё
        s, e = ranges[0]
        buttons.append([
            _cb(f"✅ Да, скачать все {total} серий",
                {"action": "season_download", "from": s, "to": e},
                "positive"),
        ])
    else:
        # Несколько частей — предлагаем выбор
        for s, e in ranges:
            count = e - s + 1
            buttons.append([
                _cb(f"📦 Серии {s}–{e}  ({count} шт.)",
                    {"action": "season_download", "from": s, "to": e},
                    "positive"),
            ])

    buttons.append([
        _cb("❌ Отмена", {"action": "back_to_episodes"}, "negative"),
    ])
    return _kb(buttons, inline=True)


# ══════════════════════════════════════════════════════════════════
# ПЛЕЕР  (главная клавиатура после отправки серии)
# ══════════════════════════════════════════════════════════════════

def make_player_keyboard(episode: int, total_episodes: int,
                          shikimori_id=None,
                          favorite: bool = False,
                          subscribed: bool = False) -> str:
    """
    Компоновка:
      [◀ Предыдущая]  [Следующая ▶]   ← навигация, самое важное
      [😐 3][👍 6][🔥 8][❤️ 10]       ← оценка
      [📋 Серии]  [🎙 Озвучка]         ← переход
      [❤️ Избранное] [🔔 Подписки] [🏠]← сервис
    """
    buttons: list[list] = []

    # ─── Строка 1: навигация по сериям ───────────────────────
    nav = []
    if episode > 1:
        nav.append(_cb(
            f"⬅️  Серия {episode - 1}",
            {"action": "select_episode", "ep": episode - 1},
            "primary",
        ))
    if episode < total_episodes:
        nav.append(_cb(
            f"Серия {episode + 1}  ➡️",
            {"action": "select_episode", "ep": episode + 1},
            "positive",
        ))
    if nav:
        buttons.append(nav)

    # ─── Строка 2: оценка ────────────────────────────────────
    if shikimori_id:
        buttons.append([
            _cb("😐 3",  {"action": "rate", "score": 3,  "sid": shikimori_id}, "secondary"),
            _cb("👍 6",  {"action": "rate", "score": 6,  "sid": shikimori_id}, "secondary"),
            _cb("🔥 8",  {"action": "rate", "score": 8,  "sid": shikimori_id}, "primary"),
            _cb("❤️ 10", {"action": "rate", "score": 10, "sid": shikimori_id}, "positive"),
        ])

    # ─── Строка 3: переходы ──────────────────────────────────
    buttons.append([
        _cb("📋 Список серий",  {"action": "back_to_episodes"}, "secondary"),
        _cb("🎙 Сменить озвучку", {"action": "back_to_voices"},  "secondary"),
    ])

    # ─── Строка 4: сервисные кнопки ─────────────────────────
    fav_label = "💔 Убрать" if favorite   else "❤️ Избранное"
    sub_label = "🔕 Отписаться" if subscribed else "🔔 Подписаться"

    buttons.append([
        _cb(fav_label,  {"action": "toggle_favorite"},     "negative" if favorite   else "secondary"),
        _cb(sub_label,  {"action": "toggle_subscription"}, "negative" if subscribed else "positive"),
        _cb("🏠 Меню",  {"action": "open_menu"},           "secondary"),
    ])

    return _kb(buttons, inline=True)


# ══════════════════════════════════════════════════════════════════
# КАРТОЧКА АНИМЕ
# ══════════════════════════════════════════════════════════════════

def make_anime_detail_keyboard(shikimori_id=None, favorite: bool = False) -> str:
    fav_label = "💔 Убрать из изб." if favorite else "❤️ В избранное"
    return _kb([
        [
            _cb(fav_label,       {"action": "toggle_favorite"},  "negative" if favorite else "positive"),
            _cb("🔙 К результатам", {"action": "back_to_search"}, "secondary"),
        ],
        [_cb("🏠 Меню", {"action": "open_menu"}, "secondary")],
    ], inline=True)


# ══════════════════════════════════════════════════════════════════
# КАЧЕСТВО
# ══════════════════════════════════════════════════════════════════

def make_quality_keyboard(current_quality: int = 720,
                           available: list | None = None) -> str:
    all_qualities = [360, 480, 720, 1080]
    qualities     = available if available else all_qualities

    row = []
    for q in qualities:
        selected = q == current_quality
        if selected:
            label = f"✅ {q}p"
            color = "positive"
        elif q == 1080:
            label = f"🔵 {q}p"
            color = "primary"
        else:
            label = f"{q}p"
            color = "secondary"
        row.append(_cb(label, {"action": "set_quality", "quality": q}, color))

    return _kb([
        row,
        [
            _cb("🔙 К сериям", {"action": "back_to_episodes"}, "secondary"),
            _cb("🏠 Меню",     {"action": "open_menu"},         "secondary"),
        ],
    ], inline=True)


# ══════════════════════════════════════════════════════════════════
# ОЦЕНКА (отдельное меню)
# ══════════════════════════════════════════════════════════════════

def make_rating_keyboard(shikimori_id) -> str:
    scores = [
        ("😐 3", 3, "secondary"),
        ("👌 5", 5, "secondary"),
        ("👍 7", 7, "primary"),
        ("🔥 9", 9, "primary"),
        ("❤️ 10", 10, "positive"),
    ]
    return _kb([
        [_cb(label, {"action": "rate", "score": s, "sid": shikimori_id}, color)
         for label, s, color in scores],
        [
            _cb("⏩ Пропустить", {"action": "cancel"},      "negative"),
            _cb("🏠 Меню",       {"action": "open_menu"},    "secondary"),
        ],
    ], inline=True)


# ══════════════════════════════════════════════════════════════════
# ПОДПИСКИ
# ══════════════════════════════════════════════════════════════════

def make_subscriptions_keyboard(subs: list) -> str:
    buttons = []
    for i, sub in enumerate(subs[:8]):
        title  = sub.get("title", "—")[:26]
        voice  = sub.get("voice_label", "")[:12]
        ep     = sub.get("last_known_episode", 0)
        paused = sub.get("paused", False)
        icon   = "⏸" if paused else "🔔"
        label  = f"{icon} {title} [{voice}] — с.{ep}"[:40]
        color  = "secondary" if paused else "primary"
        buttons.append([_cb(label, {"action": "sub_manage", "idx": i}, color)])

    buttons.append([
        _cb("🔕 Отписаться от всех", {"action": "unsub_all"},   "negative"),
        _cb("🏠 Меню",               {"action": "open_menu"},    "secondary"),
    ])
    return _kb(buttons)


def make_sub_manage_keyboard(sub: dict, idx: int) -> str:
    sid    = sub.get("shikimori_id", "")
    tid    = sub.get("translation_id", "0")
    paused = sub.get("paused", False)

    return _kb([
        [
            _cb("▶ Возобновить" if paused else "⏸ На паузу",
                {"action": "sub_toggle_pause", "sid": sid, "tid": tid},
                "positive" if paused else "primary"),
            _cb("🗑 Отписаться",
                {"action": "sub_delete", "sid": sid, "tid": tid},
                "negative"),
        ],
        [_cb("🔙 К подпискам", {"action": "open_subscriptions"}, "secondary")],
    ], inline=True)


# ══════════════════════════════════════════════════════════════════
# ИСТОРИЯ
# ══════════════════════════════════════════════════════════════════

def make_history_keyboard() -> str:
    return _kb([
        [
            _cb("🗑 Очистить историю", {"action": "clear_history"}, "negative"),
            _cb("🏠 Меню",             {"action": "open_menu"},      "secondary"),
        ],
    ], inline=True)


# ══════════════════════════════════════════════════════════════════
# УВЕДОМЛЕНИЕ О НОВОЙ СЕРИИ
# ══════════════════════════════════════════════════════════════════

def make_new_episode_keyboard(shikimori_id: str, episode: int,
                               translation_id: str) -> str:
    return _kb([
        [
            _cb("▶️ Смотреть сейчас",
                {"action": "notify_watch", "sid": shikimori_id,
                 "ep": episode, "tid": translation_id},
                "positive"),
            _cb("🔕 Отписаться",
                {"action": "sub_delete", "sid": shikimori_id, "tid": translation_id},
                "negative"),
        ],
        [_cb("🏠 Меню", {"action": "open_menu"}, "secondary")],
    ], inline=True)


# ══════════════════════════════════════════════════════════════════
# АДМИН-МЕНЮ
# ══════════════════════════════════════════════════════════════════

def make_admin_keyboard() -> str:
    return _kb([
        [
            _btn("📊 Статистика",  {"action": "admin_stats"},            "primary"),
            _btn("📡 Трафик",      {"action": "admin_traffic"},          "primary"),
        ],
        [
            _btn("👥 Пользователи", {"action": "admin_users"},           "secondary"),
            _btn("💾 Кеш",          {"action": "admin_cache"},           "secondary"),
        ],
        [
            _btn("🔔 Подписки",    {"action": "admin_subs"},             "positive"),
            _btn("📢 Рассылка",    {"action": "admin_broadcast_prompt"}, "negative"),
        ],
        [
            _btn("🗑 Очистить кеш", {"action": "admin_clear_cache"},     "negative"),
            _btn("🏠 Меню",         {"action": "open_menu"},             "secondary"),
        ],
    ])
