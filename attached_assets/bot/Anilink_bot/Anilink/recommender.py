from anime_parsers_ru import ShikimoriParser
from db import get_watched

_shiki = ShikimoriParser()

# Маппинг русских жанров → ID для shikimori фильтра
GENRE_MAP = {
    "экшен": "1-Action",
    "экшн": "1-Action",
    "приключения": "2-Adventure",
    "комедия": "4-Comedy",
    "драма": "8-Drama",
    "фэнтези": "10-Fantasy",
    "фантастика": "24-Sci-Fi",
    "ужасы": "14-Horror",
    "романтика": "22-Romance",
    "школа": "23-School",
    "психологическое": "40-Psychological",
    "боевые искусства": "17-Martial-Arts",
    "сверхъестественное": "37-Supernatural",
    "меха": "18-Mecha",
    "повседневность": "36-Slice-of-Life",
    "исекай": "130-Isekai",
    "перерождение": "106-Reincarnation",
    "реинкарнация": "106-Reincarnation",
    "выживание": "141-Survival",
    "триллер": "117-Suspense",
    "исторический": "13-Historical",
    "спорт": "30-Sports",
    "космос": "29-Space",
    "гарем": "35-Harem",
    "военное": "38-Military",
    "детектив": "39-Detective",
    "вампиры": "32-Vampire",
    "самураи": "21-Samurai",
    "музыка": "19-Music",
    "магия": "10-Fantasy",
    "сёнен": "27-Shounen",
    "сёдзё": "25-Shoujo",
    "зомби": "37-Supernatural",
}


def parse_genres_from_text(text: str) -> list[str]:
    """Извлекает жанры из текста вида '#экшен #перерождение'"""
    genres = []
    for word in text.lower().split():
        if word.startswith("#"):
            tag = word[1:].strip('.!,?:;()[]{}<>"\'`')
            if tag in GENRE_MAP:
                genres.append(GENRE_MAP[tag])
    return genres


def search_by_genres(genre_ids: list[str], limit_pages: int = 2) -> list:
    """
    Ищет аниме по списку жанров через Shikimori.
    Возвращает список аниме.
    """
    try:
        results = _shiki.get_anime_list(
            genres=genre_ids,
            sort_by="rating",
            page_limit=limit_pages
        )
        return results
    except Exception as e:
        print(f"[search_by_genres] Ошибка: {e}")
        return []


def get_recommendations(user_id: int, limit: int = 5) -> list:
    """
    Рекомендации на основе просмотренных аниме пользователя.
    Смотрим жанры высокооцененных → ищем похожие.
    """
    watched = get_watched(user_id)
    if not watched:
        return []

    # Берём жанры из аниме с оценкой >= 7 (или без оценки)
    genre_score: dict[str, float] = {}
    for item in watched:
        score = item["rating"] if item["rating"] is not None else 7.0
        if score < 5:
            continue
        for g in item["genres"]:
            genre_score[g] = genre_score.get(g, 0) + score

    if not genre_score:
        return []

    # Топ-3 жанра
    top_genres_ru = sorted(genre_score, key=genre_score.get, reverse=True)[:3]

    # Конвертим в ID shikimori
    top_genre_ids = [GENRE_MAP[g] for g in top_genres_ru if g in GENRE_MAP]
    if not top_genre_ids:
        return []

    # Уже просмотренные — исключаем
    watched_ids = {w["shikimori_id"] for w in watched}

    results = search_by_genres(top_genre_ids, limit_pages=1)
    recs = [r for r in results if r.get("shikimori_id") not in watched_ids]
    return recs[:limit]
