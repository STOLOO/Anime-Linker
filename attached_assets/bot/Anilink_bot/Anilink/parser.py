"""
parser.py — многоисточниковый парсер AniLink

Приоритет источников (по качеству):
  1. smotret-anime.online  — множество студий, до 1080p FHD
  2. AniLibria API v3      — только их озвучка, до 1080p FHD
  3. Kodik                 — все остальные студии, макс 720p (фолбэк)

translation_id кодирует источник:
  "smotret_12345"    → smotret-anime (перевод #12345)
  "anilibria_678"    → AniLibria (тайтл #678)
  "990"              → Kodik (числовой ID перевода)
"""

from __future__ import annotations

import re
import difflib
import concurrent.futures
import time
import json as _json
from typing import List, Dict, Optional

import requests
from anime_parsers_ru import KodikParser, ShikimoriParser
from anime_parsers_ru import errors as apr_errors

# ──────────────────────────────────────────────────────────
# КЛИЕНТЫ
# ──────────────────────────────────────────────────────────

_kodik = KodikParser(token=None, use_cache=True)
_shiki = ShikimoriParser()

_S = requests.Session()
_S.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AniLinkBot/4.0",
    "Accept": "application/json, text/html, */*",
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
})

_HTTP_TIMEOUT = 12

# smotret-anime (anime365)
_SMOTRET_BASE = "https://smotret-anime.online"
# AniLibria
_ANILIBRIA_BASE = "https://api.anilibria.tv/v3"
_ANILIBRIA_CDN  = "https://cache.libria.fun"


# ──────────────────────────────────────────────────────────
# НОРМАЛИЗАЦИЯ / ТРАНСЛИТ
# ──────────────────────────────────────────────────────────

_TRANSLIT = {
    'а':'a','б':'b','в':'v','г':'g','д':'d','е':'e','ё':'yo','ж':'zh',
    'з':'z','и':'i','й':'j','к':'k','л':'l','м':'m','н':'n','о':'o',
    'п':'p','р':'r','с':'s','т':'t','у':'u','ф':'f','х':'kh','ц':'ts',
    'ч':'ch','ш':'sh','щ':'shch','ъ':'','ы':'y','ь':'','э':'e','ю':'yu','я':'ya',
}

def _translit(s: str) -> str:
    return ''.join(_TRANSLIT.get(ch, ch) for ch in s.lower())

def _normalize(s: str) -> str:
    s = s.lower().strip()
    s = re.sub(r'[^\w\s]', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()

def _words(s: str) -> set:
    return set(re.findall(r'[a-zа-яё0-9]+', s.lower()))


# ──────────────────────────────────────────────────────────
# АЛИАСЫ (разговорное → поисковый запрос)
# ──────────────────────────────────────────────────────────

_ALIASES: dict[str, str] = {
    "джоджо": "ДжоДжо", "jojo": "JoJo", "джо джо": "ДжоДжо",
    "аот": "Атака Титанов", "атака на титанов": "Атака Титанов",
    "снк": "Shingeki no Kyojin", "атака гигантов": "Shingeki no Kyojin",
    "ван пис": "One Piece", "ванпис": "One Piece",
    "наруто": "Naruto", "блич": "Bleach",
    "клинок": "Kimetsu no Yaiba", "клинок демона": "Kimetsu no Yaiba", "дс": "Kimetsu no Yaiba",
    "мха": "Boku no Hero Academia", "геройская академия": "Boku no Hero Academia",
    "сао": "Sword Art Online", "мастера меча онлайн": "Sword Art Online",
    "резеро": "Re:Zero", "рэ зеро": "Re:Zero",
    "фма": "Fullmetal Alchemist", "стальной алхимик": "Fullmetal Alchemist",
    "тетрадь смерти": "Death Note", "днт": "Death Note",
    "токийский гуль": "Tokyo Ghoul", "токийский гуль ре": "Tokyo Ghoul:re",
    "хвост феи": "Fairy Tail", "хвост дракона": "Fairy Tail",
    "хантер": "Hunter x Hunter", "хантер хантер": "Hunter x Hunter",
    "охотник за охотником": "Hunter x Hunter",
    "ванпанч": "One Punch Man", "ван панч": "One Punch Man", "опм": "One Punch Man",
    "оверлорд": "Overlord",
    "черный клевер": "Black Clover", "чёрный клевер": "Black Clover",
    "сага о винланде": "Vinland Saga",
    "бензопила": "Chainsaw Man", "чейнсоу": "Chainsaw Man",
    "шпион и семья": "Spy x Family",
    "магическая битва": "Jujutsu Kaisen", "дзюдзюцу кайсен": "Jujutsu Kaisen",
    "моб психо": "Mob Psycho 100",
    "евангелион": "Neon Genesis Evangelion", "нгэ": "Neon Genesis Evangelion",
    "штейнсгейт": "Steins Gate",
    "нгнл": "No Game No Life",
    "код гиас": "Code Geass", "гиас": "Code Geass",
    "токийские мстители": "Tokyo Revengers", "токрев": "Tokyo Revengers",
    "оши но ко": "Oshi no Ko",
    "фрирен": "Frieren",
    "бездомный бог": "Noragami",
    "ковбой бибоп": "Cowboy Bebop",
    "боруто": "Boruto", "драгон болл": "Dragon Ball", "доктор стоун": "Dr. Stone",
    "берсерк": "Berserk", "дорохедоро": "Dorohedoro",
    "призрак в доспехах": "Ghost in the Shell",
    "эрго прокси": "Ergo Proxy", "хеллсинг": "Hellsing",
    "паразит": "Kiseijuu", "паразиты": "Kiseijuu",
    "будущий дневник": "Mirai Nikki",
    "элфийская песнь": "Elfen Lied",
    "акира": "Akira",
    "твое имя": "Kimi no Na wa", "твоё имя": "Kimi no Na wa",
    "унесённые призраками": "Sen to Chihiro no Kamikakushi",
    "ходячий замок": "Howl no Ugoku Shiro",
    "апрельская ложь": "Shigatsu wa Kimi no Uso",
    "тетрадь дружбы нацумэ": "Natsume Yuujinchou",
    "шпион": "Spy x Family",
}


# ──────────────────────────────────────────────────────────
# РЕЛЕВАНТНОСТЬ
# ──────────────────────────────────────────────────────────

def _relevance(item: Dict, query: str) -> float:
    q     = _normalize(query)
    q_t   = _translit(q)
    title = _normalize(item.get("title") or "")
    orig  = _normalize(item.get("original_title") or "")
    title_t = _translit(title)
    orig_t  = _translit(orig)

    score = 0.0
    for t, tt in [(title, title_t), (orig, orig_t)]:
        if q == t or q_t == tt:       score += 200
        elif t.startswith(q) or tt.startswith(q_t): score += 100
        elif q in t or q_t in tt:     score += 60
        r  = difflib.SequenceMatcher(None, q, t).ratio();  score += r  * 50
        r2 = difflib.SequenceMatcher(None, q_t, tt).ratio(); score += r2 * 45
        if len(q) >= 3 and len(t) > len(q):
            best = max(
                difflib.SequenceMatcher(None, q, t[i:i+len(q)+5]).ratio()
                for i in range(0, max(1, len(t) - len(q)), max(1, len(q) // 2))
            )
            score += best * 40

    q_words   = _words(q)
    q_words_t = {_translit(w) for w in q_words}
    for t, tt in [(title, orig), (title_t, orig_t)]:
        t_words = _words(t)
        if q_words:   score += 25 * len(q_words   & t_words) / len(q_words)
        if q_words_t: score += 20 * len(q_words_t & {_translit(w) for w in _words(tt)}) / len(q_words_t)
    try:
        score += float(item.get("rating") or 0) * 0.3
    except Exception:
        pass
    return score


# ══════════════════════════════════════════════════════════
# SOURCE 1: smotret-anime.online  (до 1080p, много студий)
# ══════════════════════════════════════════════════════════

def _shiki_get_mal_id(shikimori_id: str) -> str | None:
    """
    Получает MAL ID через Shikimori API.
    Для многих тайтлов Shikimori ID == MAL ID, но не всегда.
    """
    try:
        r = _S.get(f"https://shikimori.one/api/animes/{shikimori_id}",
                   headers={"User-Agent": "AniLinkBot/4.0"},
                   timeout=8)
        data = r.json()
        mal_id = data.get("mal_id") or data.get("myanimelist_id")
        if mal_id:
            return str(mal_id)
    except Exception:
        pass
    return None


def _smotret_find_anime_id(shikimori_id: str, title: str = "",
                            original_title: str = "") -> int | None:
    """
    Ищет внутренний ID аниме на smotret-anime.
    Порядок попыток:
      1. По Shikimori ID напрямую (часто == MAL ID)
      2. По реальному MAL ID из Shikimori API
      3. По оригинальному названию (английское/японское)
      4. По русскому названию
    """
    candidates: list[str] = [shikimori_id]

    # Параллельно получаем MAL ID — он может отличаться от Shikimori ID
    mal_id = _shiki_get_mal_id(shikimori_id)
    if mal_id and mal_id != shikimori_id:
        candidates.insert(1, mal_id)

    # Шаг 1–2: поиск по числовым ID
    for mid in candidates:
        try:
            r = _S.get(f"{_SMOTRET_BASE}/api/anime",
                       params={"myanimelist_id": mid, "limit": 1,
                               "fields": "id,myanimelist_id,titles"},
                       timeout=_HTTP_TIMEOUT)
            data = r.json()
            items = data.get("data", [])
            if items:
                return items[0]["id"]
        except Exception:
            pass

    # Шаг 3–4: поиск по названию (оригинал важнее — меньше омонимов)
    for q in [t for t in [original_title, title] if t]:
        try:
            r = _S.get(f"{_SMOTRET_BASE}/api/anime",
                       params={"limit": 5, "titles": q,
                               "fields": "id,myanimelist_id,titles"},
                       timeout=_HTTP_TIMEOUT)
            data = r.json()
            items = data.get("data", [])
            if not items:
                continue
            # Выбираем лучшее совпадение по русскому названию
            best = max(items, key=lambda x: max(
                difflib.SequenceMatcher(
                    None, _normalize(q),
                    _normalize((x.get("titles") or {}).get(lang, ""))
                ).ratio()
                for lang in ("ru", "en", "romaji")
            ))
            # Принимаем только если совпадение достаточно хорошее
            ru_title = (best.get("titles") or {}).get("ru", "")
            score = difflib.SequenceMatcher(
                None, _normalize(q), _normalize(ru_title)
            ).ratio()
            if score >= 0.55 or original_title == q:
                return best["id"]
        except Exception:
            pass
    return None


def _smotret_get_voices(smotret_anime_id: int, episode: int = 1) -> list[dict]:
    """
    Возвращает список русских озвучек для указанного эпизода.
    """
    try:
        r = _S.get(f"{_SMOTRET_BASE}/api/series",
                   params={
                       "anime_id": smotret_anime_id,
                       "number": episode,
                       "limit": 1,
                       "fields": "id,number,translations",
                   },
                   timeout=_HTTP_TIMEOUT)
        data = r.json()
        series_list = data.get("data", [])
        if not series_list:
            return []

        translations = series_list[0].get("translations", [])
        voices = []
        for t in translations:
            lang = (t.get("lang") or "").lower()
            if lang not in ("ru", ""):
                continue
            kind = (t.get("type_kind") or "").lower()
            if kind not in ("voice", ""):
                continue
            tid = t.get("id")
            if not tid:
                continue
            author = (t.get("author_name") or t.get("title") or "Озвучка").strip()
            # Определяем максимальное качество из поля
            max_q = int(t.get("max_quality") or t.get("height") or 720)
            if max_q < 480:
                max_q = 720  # безопасный дефолт

            voices.append({
                "label":          author,
                "translation_id": f"smotret_{tid}",
                "type":           "voice",
                "source":         "smotret",
                "max_quality":    max_q,
                "episodes_count": 0,  # заполним позже
                "_smotret_ep_id": series_list[0].get("id"),
            })
        return voices
    except Exception as e:
        print(f"[smotret_voices] anime={smotret_anime_id} ep={episode}: {e}")
        return []


def _smotret_get_episodes_count(smotret_anime_id: int) -> int:
    """Получает количество серий у тайтла."""
    try:
        r = _S.get(f"{_SMOTRET_BASE}/api/series",
                   params={"anime_id": smotret_anime_id, "limit": 1,
                           "fields": "id,number"},
                   timeout=_HTTP_TIMEOUT)
        # Получаем последнюю доступную серию
        r2 = _S.get(f"{_SMOTRET_BASE}/api/series",
                    params={"anime_id": smotret_anime_id, "limit": 1,
                            "order": "-number", "fields": "id,number"},
                    timeout=_HTTP_TIMEOUT)
        data = r2.json()
        items = data.get("data", [])
        if items:
            return int(items[0].get("number") or 1)
        return 0
    except Exception:
        return 0


def _smotret_get_stream_url(smotret_translation_id: str,
                             quality: int = 1080) -> str | None:
    """
    Извлекает прямую ссылку на видеопоток.

    smotret-anime отдаёт embed-страницу с JavaScript-конфигом;
    парсим оттуда m3u8-URL или прямой mp4.
    """
    raw_id = str(smotret_translation_id).replace("smotret_", "")
    try:
        # Запрашиваем embed
        r = _S.get(
            f"{_SMOTRET_BASE}/api/translations/embed/{raw_id}",
            headers={"Referer": f"{_SMOTRET_BASE}/"},
            timeout=_HTTP_TIMEOUT,
        )
        content = r.text

        # Ищем m3u8 (HLS — лучший вариант)
        m3u8 = re.search(r'["\']?(https?://[^"\'>\s]+\.m3u8[^"\'>\s]*)["\']?',
                         content)
        if m3u8:
            return _pick_quality_m3u8(m3u8.group(1), quality)

        # Ищем в JSON-конфиге плеера
        json_match = re.search(r'playerConfig\s*=\s*(\{.+?\});', content,
                               re.DOTALL)
        if json_match:
            try:
                cfg = _json.loads(json_match.group(1))
                src = (cfg.get("src") or cfg.get("file") or
                       cfg.get("hls") or "")
                if src and ".m3u8" in src:
                    return _pick_quality_m3u8(src, quality)
                if src and ("mp4" in src or "http" in src):
                    return src
            except Exception:
                pass

        # Ищем любой mp4
        mp4 = re.search(r'["\']?(https?://[^"\'>\s]+\.mp4[^"\'>\s]*)["\']?',
                        content)
        if mp4:
            return mp4.group(1)

        # Ищем "file" или "src" атрибуты
        src_match = re.search(r'"(?:file|src|url)"\s*:\s*"(https?://[^"]+)"',
                              content)
        if src_match:
            return src_match.group(1)

        return None
    except Exception as e:
        print(f"[smotret_stream] id={raw_id}: {e}")
        return None


def _pick_quality_m3u8(master_url: str, quality: int) -> str:
    """
    Если это master playlist — выбираем подходящий вариант качества.
    Иначе возвращаем как есть.
    """
    try:
        r = _S.get(master_url, timeout=8)
        text = r.text
        if "#EXTM3U" not in text or "#EXT-X-STREAM-INF" not in text:
            return master_url  # Уже media playlist

        # Парсим варианты
        lines = text.splitlines()
        variants: list[tuple[int, str]] = []
        for i, line in enumerate(lines):
            if "#EXT-X-STREAM-INF" in line:
                res_match = re.search(r'RESOLUTION=(\d+)x(\d+)', line)
                if res_match and i + 1 < len(lines):
                    h = int(res_match.group(2))
                    uri = lines[i + 1].strip()
                    if not uri.startswith("http"):
                        base = master_url.rsplit("/", 1)[0]
                        uri = f"{base}/{uri}"
                    variants.append((h, uri))

        if not variants:
            return master_url

        # Выбираем ближайшее к запрошенному качеству (не выше)
        exact = [(h, u) for h, u in variants if h <= quality]
        if exact:
            best = max(exact, key=lambda x: x[0])
        else:
            best = min(variants, key=lambda x: abs(x[0] - quality))

        return best[1]
    except Exception:
        return master_url


# ══════════════════════════════════════════════════════════
# SOURCE 2: AniLibria API v3  (только их озвучка, 1080p)
# ══════════════════════════════════════════════════════════

def _anilibria_search(query: str, limit: int = 5) -> list[dict]:
    try:
        r = _S.get(f"{_ANILIBRIA_BASE}/title/search",
                   params={"search": query, "limit": limit,
                           "filter": "id,names,player,type,status"},
                   timeout=_HTTP_TIMEOUT)
        r.raise_for_status()
        data = r.json()
        return data.get("list", []) if isinstance(data, dict) else []
    except Exception as e:
        print(f"[anilibria_search] {query!r}: {e}")
        return []


def _anilibria_by_id(anilibria_id: int | str) -> dict | None:
    try:
        r = _S.get(f"{_ANILIBRIA_BASE}/title",
                   params={"id": anilibria_id}, timeout=_HTTP_TIMEOUT)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"[anilibria_by_id] {anilibria_id}: {e}")
        return None


def _anilibria_match(title: str, original_title: str = "") -> dict | None:
    candidates: list[dict] = []
    for q in [t for t in [title, original_title] if t]:
        candidates.extend(_anilibria_search(q, 5))
        if candidates:
            break
    if not candidates:
        return None

    best, best_score = None, 0.0
    for c in candidates:
        names = c.get("names") or {}
        for cmp in [names.get("ru", ""), names.get("en", "")]:
            s = difflib.SequenceMatcher(None, _normalize(title),
                                        _normalize(cmp)).ratio()
            if s > best_score:
                best_score, best = s, c
        if original_title:
            for cmp in [names.get("ru", ""), names.get("en", "")]:
                s = difflib.SequenceMatcher(None, _normalize(original_title),
                                            _normalize(cmp)).ratio()
                if s > best_score:
                    best_score, best = s, c

    if not best or best_score < 0.60:
        return None

    full = _anilibria_by_id(best["id"])
    if not full:
        return None

    player = full.get("player") or {}
    ep_info = player.get("episodes") or {}
    ep_first = int(ep_info.get("first") or 1)
    ep_last  = int(ep_info.get("last") or 1)

    episodes_list: dict[int, dict] = {}
    for ep_key, ep_data in (player.get("list") or {}).items():
        try:
            hls = ep_data.get("hls") or {}
            episodes_list[int(ep_key)] = {
                "fhd": hls.get("fhd"),
                "hd":  hls.get("hd"),
                "sd":  hls.get("sd"),
            }
        except Exception:
            pass

    return {
        "id":              best["id"],
        "episodes_count":  max(1, ep_last - ep_first + 1),
        "episodes_list":   episodes_list,
    }


def _anilibria_hls(path: str) -> str:
    if not path:
        return ""
    return path if path.startswith("http") else f"{_ANILIBRIA_CDN}{path}"


def _anilibria_get_stream(translation_id: str, episode: int,
                           quality: int = 1080) -> str | None:
    ali_id = str(translation_id).replace("anilibria_", "")
    full = _anilibria_by_id(ali_id)
    if not full:
        return None
    player  = full.get("player") or {}
    ep_list = player.get("list") or {}
    ep_data = ep_list.get(episode) or ep_list.get(str(episode))
    if not ep_data:
        keys = [int(k) for k in ep_list if str(k).isdigit()]
        if keys:
            closest = min(keys, key=lambda k: abs(k - episode))
            ep_data = ep_list.get(closest) or ep_list.get(str(closest))
    if not ep_data:
        return None
    hls = ep_data.get("hls") or {}
    if quality >= 1080 and hls.get("fhd"): return _anilibria_hls(hls["fhd"])
    if quality >= 720  and hls.get("hd"):  return _anilibria_hls(hls["hd"])
    if hls.get("sd"):                       return _anilibria_hls(hls["sd"])
    for k in ("fhd", "hd", "sd"):
        if hls.get(k):
            return _anilibria_hls(hls[k])
    return None


# ══════════════════════════════════════════════════════════
# SOURCE 3: Kodik (фолбэк, макс 720p)
# ══════════════════════════════════════════════════════════

def _kodik_search_safe(query: str) -> List[Dict]:
    try:
        return _kodik.search(title=query, limit=50,
                             include_material_data=True, only_anime=True)
    except apr_errors.NoResults:
        return []
    except Exception as e:
        print(f"[kodik_search] {query!r}: {e}")
        return []


def _shiki_search_safe(query: str) -> List[Dict]:
    try:
        results = _shiki.get_anime_list(search=query, sort_by="rating",
                                         page_limit=1)
        out = []
        for r in results or []:
            sid = str(r.get("shikimori_id") or r.get("id") or "")
            if not sid:
                continue
            img = r.get("image") or {}
            out.append({
                "shikimori_id":   sid,
                "title":          r.get("russian") or r.get("title") or "",
                "original_title": r.get("name") or r.get("title_orig") or "",
                "year":           str(r.get("aired_on", "") or "")[:4],
                "rating":         r.get("score") or "",
                "genres":         [g.get("russian") or g.get("name", "")
                                   for g in (r.get("genres") or [])],
                "description":    r.get("description") or "",
                "image":          (img.get("original") or img.get("preview") or "")
                                  if isinstance(img, dict) else "",
                "_from_shiki":    True,
            })
        return out
    except Exception as e:
        print(f"[shiki_search] {query!r}: {e}")
        return []


def _normalize_raw(item: Dict) -> Dict:
    mat = item.get("material_data") or {}
    return {
        "shikimori_id":   str(item.get("shikimori_id") or ""),
        "title":          item.get("title") or mat.get("title") or "",
        "original_title": item.get("title_orig") or "",
        "year":           item.get("year") or "",
        "rating":         mat.get("shikimori_rating") or "",
        "genres":         mat.get("genres") or [],
        "description":    mat.get("description") or "",
        "image":          mat.get("poster_url") or "",
    }


def _kodik_get_voices(shikimori_id: str) -> list[dict]:
    try:
        info = _kodik.get_info(id=shikimori_id, id_type="shikimori")
        voices = []
        ep_count = info.get("series_count") or 0
        for t in info.get("translations", []):
            voices.append({
                "label":          t.get("name") or "Озвучка",
                "translation_id": str(t.get("id") or ""),
                "type":           t.get("type") or "voice",
                "source":         "kodik",
                "max_quality":    720,
                "episodes_count": ep_count,
            })
        return voices
    except Exception as e:
        print(f"[kodik_voices] {shikimori_id}: {e}")
        return []


def _kodik_get_link(shikimori_id: str, episode: int,
                     translation_id: str, quality: int = 720) -> str | None:
    kodik_q = min(int(quality), 720)
    try:
        return _kodik.get_m3u8_playlist_link(
            id=shikimori_id, id_type="shikimori",
            seria_num=episode, translation_id=translation_id,
            quality=kodik_q,
        )
    except apr_errors.QualityNotFound:
        for fq in [480, 360]:
            try:
                return _kodik.get_m3u8_playlist_link(
                    id=shikimori_id, id_type="shikimori",
                    seria_num=episode, translation_id=translation_id,
                    quality=fq,
                )
            except Exception:
                continue
        return None
    except Exception as e:
        print(f"[kodik_link] {shikimori_id} ep={episode}: {e}")
        return None


# ──────────────────────────────────────────────────────────
# Определение источника по translation_id
# ──────────────────────────────────────────────────────────

def _source(tid: str) -> str:
    tid = str(tid)
    if tid.startswith("smotret_"):   return "smotret"
    if tid.startswith("anilibria_"): return "anilibria"
    return "kodik"


# ══════════════════════════════════════════════════════════
# ПУБЛИЧНЫЙ API
# ══════════════════════════════════════════════════════════

def search(query: str) -> List[Dict]:
    """
    Многоисточниковый поиск аниме (Kodik + Shikimori).
    Дедупликация по shikimori_id, сортировка по релевантности.
    """
    q_norm = _normalize(query)
    alias  = _ALIASES.get(q_norm)

    kodik_queries = [query]
    if alias and _normalize(alias) != q_norm:
        kodik_queries.append(alias)

    futures: dict = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(kodik_queries) + 2) as ex:
        for q in kodik_queries:
            futures[ex.submit(_kodik_search_safe, q)] = "kodik"
        futures[ex.submit(_shiki_search_safe, query)] = "shiki"
        if alias:
            futures[ex.submit(_shiki_search_safe, alias)] = "shiki_alias"

        raw_all: List[Dict] = []
        for fut in concurrent.futures.as_completed(futures):
            raw_all.extend(fut.result() or [])

    seen: dict[str, Dict] = {}
    for item in raw_all:
        sid = (item.get("shikimori_id") or "").strip()
        if not sid:
            continue
        norm = item if item.get("_from_shiki") else _normalize_raw(item)
        norm["shikimori_id"] = sid
        if sid not in seen:
            seen[sid] = norm
        else:
            for k, v in norm.items():
                if v and not seen[sid].get(k):
                    seen[sid][k] = v

    items = list(seen.values())
    items.sort(key=lambda x: _relevance(x, query), reverse=True)
    return items[:20]


def get_voices(shikimori_id: str, episode: int = 1,
               title: str = "", original_title: str = "") -> List[Dict]:
    """
    Возвращает список озвучек для аниме по трём источникам параллельно.

    Порядок в результирующем списке:
      1. smotret-anime (до 1080p, много студий)
      2. AniLibria (их озвучка, 1080p)
      3. Kodik (720p, остальные студии которых нет выше)
    """

    def _fetch_smotret():
        smotret_id = _smotret_find_anime_id(shikimori_id, title, original_title)
        if not smotret_id:
            return [], 0, 0
        ep_count = _smotret_get_episodes_count(smotret_id)
        voices   = _smotret_get_voices(smotret_id, episode=1)
        return voices, ep_count, smotret_id

    def _fetch_anilibria():
        if not (title or original_title):
            return None
        return _anilibria_match(title, original_title)

    def _fetch_kodik():
        return _kodik_get_voices(shikimori_id)

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        f_smotret    = ex.submit(_fetch_smotret)
        f_anilibria  = ex.submit(_fetch_anilibria)
        f_kodik      = ex.submit(_fetch_kodik)

        smotret_voices, smotret_ep_count, smotret_id = f_smotret.result()
        ali_data    = f_anilibria.result()
        kodik_voices = f_kodik.result()

    # Проставляем кол-во серий из smotret
    if smotret_ep_count:
        for v in smotret_voices:
            v["episodes_count"] = smotret_ep_count

    # ─── Собираем финальный список ───────────────────────────
    result: List[Dict] = []

    # 1. smotret-anime (дедупликация по label)
    smotret_labels: set[str] = set()
    for v in smotret_voices:
        label = (v.get("label") or "").lower().strip()
        smotret_labels.add(label)
        v["_smotret_anime_id"] = smotret_id
        result.append(v)

    # 2. AniLibria (только если НЕ уже есть в smotret)
    if ali_data and ali_data.get("episodes_count", 0) > 0:
        ali_label = "anilibria"
        if ali_label not in smotret_labels:
            result.append({
                "label":          "AniLibria 🔥",
                "translation_id": f"anilibria_{ali_data['id']}",
                "type":           "voice",
                "source":         "anilibria",
                "max_quality":    1080,
                "episodes_count": ali_data["episodes_count"],
                "_episodes_list": ali_data["episodes_list"],
            })

    # 3. Kodik — добавляем только те студии, которых нет в smotret
    for kv in kodik_voices:
        kv_label = _normalize(kv.get("label") or "")
        # Проверяем пересечение: если smotret уже содержит эту студию — пропускаем
        already = any(
            difflib.SequenceMatcher(None, kv_label, lbl).ratio() > 0.7
            for lbl in smotret_labels
        )
        if not already:
            # Если smotret нашёл тайтл, то все студии на smotret покрыты.
            # Kodik добавляем только если smotret не нашёл тайтл вообще.
            if not smotret_voices:
                result.append(kv)
            # Иначе Kodik как дублирующий фолбэк — не добавляем

    # Если вообще ничего не нашли из HD-источников — добавляем Kodik
    if not result:
        result.extend(kodik_voices)

    return result


def get_video_link(shikimori_id: str, episode: int,
                   translation_id: str, quality: int = 1080) -> Optional[str]:
    """
    Возвращает прямой URL на HLS/MP4 поток.
    Источник определяется по префиксу translation_id.
    """
    src = _source(translation_id)

    if src == "smotret":
        url = _smotret_get_stream_url(translation_id, quality)
        if url:
            return url
        # Смотрим, есть ли фолбэк в Kodik с тем же именем студии
        print(f"[get_video_link] smotret failed for {translation_id} ep={episode}, no fallback")
        return None

    if src == "anilibria":
        return _anilibria_get_stream(translation_id, episode, quality)

    # Kodik
    return _kodik_get_link(shikimori_id, episode, translation_id, quality)


def get_available_qualities(shikimori_id: str, episode: int,
                             translation_id: str) -> List[int]:
    """Возвращает список доступных качеств."""
    src = _source(translation_id)
    if src == "smotret":
        # Для smotret пробуем получить master playlist и посмотреть варианты
        url = _smotret_get_stream_url(translation_id, 1080)
        if url and ".m3u8" in url:
            try:
                r = _S.get(url, timeout=8)
                text = r.text
                if "#EXT-X-STREAM-INF" in text:
                    heights = sorted(set(
                        int(m.group(2))
                        for m in re.finditer(r'RESOLUTION=(\d+)x(\d+)', text)
                    ), reverse=True)
                    return heights if heights else [720]
            except Exception:
                pass
        return [1080, 720, 480]

    if src == "anilibria":
        ali_id = str(translation_id).replace("anilibria_", "")
        try:
            full = _anilibria_by_id(ali_id)
            ep_list = (full or {}).get("player", {}).get("list", {})
            ep_data = ep_list.get(episode) or ep_list.get(str(episode)) or {}
            hls = ep_data.get("hls") or {}
            qs = []
            if hls.get("fhd"): qs.append(1080)
            if hls.get("hd"):  qs.append(720)
            if hls.get("sd"):  qs.append(480)
            return qs or [720]
        except Exception:
            return [1080, 720, 480]

    # Kodik
    try:
        _, max_q = _kodik.get_link(
            id=shikimori_id, id_type="shikimori",
            seria_num=episode, translation_id=translation_id,
        )
        return [q for q in [360, 480, 720] if q <= min(int(max_q or 720), 720)]
    except Exception:
        return [360, 480, 720]
