import os
import time
import tempfile
import subprocess
import requests
import random
import re
import json
import vk_api as vk_api_lib
from typing import Optional

import config
from logger import log
import search_cache


# ============================================
# МАСКИРОВКА НАЗВАНИЙ
# ============================================

_RANDOM_WORDS = [
    "Классные моменты", "Сборник", "Нарезка", "Лучшее", "Обзор",
    "Реакция", "Подборка", "Топ", "Сцена", "Монтаж", "Без названия",
    "Видео", "Clip", "Moments", "Compilation", "Highlights",
]

_RANDOM_DESCRIPTIONS = [
    "Интересная подборка игровых моментов.",
    "Реакция и обсуждение свежих новостей индустрии.",
    "Юмористическая нарезка без контекста.",
    "Мнение эксперта о современных технологиях.",
    "Стрим с друзьями, отвечаем на вопросы зрителей.",
    "Разбор популярного мема и его влияние на поп-культуру.",
    "Музыкальная подборка для фона.",
    "Трейлер фанатского проекта.",
    "Ежедневная порция позитива и хорошего настроения.",
    "Не пропустите самое интересное в этом выпуске!",
]


def generate_safe_title(original_title: str) -> str:
    masked = re.sub(r'[А-Яа-яA-Za-zЁё]', '', original_title)
    numbers = re.findall(r'\d+', masked)
    if numbers:
        masked = ' '.join(numbers[:2])
    else:
        masked = ""
    if len(masked.strip()) < 3:
        masked = f"{random.randint(100, 999)}"
    result = f"{random.choice(_RANDOM_WORDS)} {masked.strip()}"
    result = re.sub(r'[^\w\s\-.,!?():]', '', result)
    return ' '.join(result.split())[:90].strip()


def generate_random_description() -> str:
    return random.choice(_RANDOM_DESCRIPTIONS)


def format_size(b):
    for unit in ["B", "KB", "MB", "GB"]:
        if b < 1024:
            return f"{b:.1f}{unit}"
        b /= 1024
    return f"{b:.1f}TB"


# ============================================
# ПРОВЕРКА ДОСТУПНОСТИ ВИДЕО В VK
# ============================================

def check_vk_video_available(owner_id: int, video_id: int) -> bool:
    """
    Проверяет, доступно ли видео в VK.
    Возвращает True если видео существует и имеет player (доступно для воспроизведения).
    """
    try:
        vk_user = vk_api_lib.VkApi(token=config.USER_TOKEN)
        vk_user_api = vk_user.get_api()
        result = vk_user_api.video.get(
            videos=f"{owner_id}_{video_id}",
            extended=0,
        )
        items = result.get("items", [])
        if not items:
            log.warning(f"VK video not found: {owner_id}_{video_id}")
            return False
        video = items[0]
        # Проверяем что видео не удалено и имеет плеер
        if video.get("can_add_to_faves") is not None or video.get("player") or video.get("duration"):
            return True
        log.warning(f"VK video has no player: {owner_id}_{video_id}")
        return False
    except Exception as e:
        err = str(e)
        if "15" in err or "204" in err or "access" in err.lower():
            log.warning(f"VK video access denied: {owner_id}_{video_id}: {e}")
            return False
        log.error(f"VK video check error: {owner_id}_{video_id}: {e}")
        # При сетевых ошибках считаем что видео доступно (не инвалидируем кеш)
        return True


# ============================================
# КОНВЕРТАЦИЯ / ЗАГРУЗКА
# ============================================

def convert_m3u8_to_mp4(m3u8_url: str, output_path: str,
                         progress_callback=None) -> tuple[bool, float, float]:
    """
    Скачивает HLS-поток через ffmpeg и сохраняет как MP4.
    Возвращает (success, file_size_mb, duration_sec).
    """
    start_time = time.time()
    try:
        log.info("FFMPEG CONVERT START")
        cmd = [
            "ffmpeg", "-y",
            "-protocol_whitelist", "file,crypto,data,http,https,tcp,tls",
            "-reconnect", "1",
            "-reconnect_streamed", "1",
            "-reconnect_delay_max", "5",
            "-i", m3u8_url,
            "-c", "copy",
            "-movflags", "+faststart",
            "-bsf:a", "aac_adtstoasc",
            "-threads", "0",
            output_path,
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=600)
        duration_sec = time.time() - start_time

        if result.returncode != 0:
            log.error(f"FFMPEG error:\n{result.stderr.decode(errors='replace')[-1000:]}")
            return False, 0, 0

        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            file_size_mb = os.path.getsize(output_path) / (1024 * 1024)
            log.info(f"FFMPEG CONVERT DONE | {file_size_mb:.1f}MB in {duration_sec:.1f}s "
                     f"({file_size_mb / duration_sec:.2f} MB/s)")
            return True, file_size_mb, duration_sec
        return False, 0, 0
    except subprocess.TimeoutExpired:
        log.error("FFMPEG TIMEOUT (600s)")
        return False, 0, 0
    except Exception as e:
        log.exception(f"FFMPEG ERROR | {e}")
        return False, 0, 0


def wait_for_video_processing(vk_api, owner_id: int, video_id: int, max_wait: int = 60):
    """Ожидает когда VK обработает загруженное видео (с экспоненциальным бэкоффом)."""
    start = time.time()
    wait_interval = 2
    while time.time() - start < max_wait:
        try:
            info = vk_api.video.get(videos=f"{owner_id}_{video_id}", extended=1)
            if info and info.get("items"):
                status = info["items"][0].get("processing")
                if status is None or status == 0:
                    log.info(f"Video {owner_id}_{video_id} is ready")
                    return True
        except Exception as e:
            log.warning(f"Video status check error: {e}")
        time.sleep(wait_interval)
        wait_interval = min(wait_interval * 1.5, 10)
    log.warning(f"Video processing timeout: {owner_id}_{video_id}")
    return True  # Возвращаем True — видео могло обработаться, просто не вернуло статус


def upload_local_file_to_vk(title: str, file_path: str,
                              progress_callback=None) -> dict | None:
    """Загружает MP4 в группу VK через токен пользователя."""
    try:
        file_size_mb = os.path.getsize(file_path) / (1024 * 1024)
        if file_size_mb > 1900:
            log.error(f"Video too large: {file_size_mb:.1f} MB")
            return None

        clean_title = generate_safe_title(title)
        safe_desc = generate_random_description()

        vk_user = vk_api_lib.VkApi(token=config.USER_TOKEN)
        vk_user_api = vk_user.get_api()

        log.info(f"UPLOAD START | {file_size_mb:.1f}MB | as: {clean_title}")
        save_result = vk_user_api.video.save(
            name=clean_title,
            description=safe_desc,
            group_id=config.STORAGE_GROUP_ID,
            is_private=0,
            wallpost=0,
        )

        upload_url = save_result["upload_url"]
        owner_id = save_result["owner_id"]
        video_id = save_result["video_id"]

        upload_start = time.time()
        with open(file_path, "rb") as f:
            resp = requests.post(
                upload_url,
                files={"video_file": f},
                timeout=1800,
                stream=False,
            )
        upload_duration = time.time() - upload_start
        resp.raise_for_status()

        upload_speed = file_size_mb / upload_duration if upload_duration > 0 else 0
        log.info(f"UPLOAD DONE | {file_size_mb:.1f}MB in {upload_duration:.1f}s "
                 f"({upload_speed:.2f} MB/s) | owner={owner_id} video={video_id}")

        # Небольшая пауза чтобы VK начал обработку
        time.sleep(3)
        wait_for_video_processing(vk_user_api, owner_id, video_id)

        return {
            "owner_id": owner_id,
            "video_id": video_id,
            "file_size_mb": file_size_mb,
            "upload_speed_mbps": upload_speed,
        }

    except Exception as e:
        log.exception(f"UPLOAD ERROR | {e}")
        return None


def forward_video(vk, owner_id: int, video_id: int, user_id: int) -> bool:
    """Отправляет видео пользователю."""
    try:
        vk.messages.send(
            user_id=user_id,
            attachment=f"video{owner_id}_{video_id}",
            random_id=random.randint(1, 2_147_483_647),
        )
        log.info(f"SEND VIDEO SUCCESS | user={user_id} video={video_id}")
        return True
    except Exception as e:
        log.exception(f"SEND VIDEO ERROR | {e}")
        return False


# ============================================
# ANISKIP — пропуск опенинга
# ============================================

ANISKIP_API = "https://api.aniskip.com/v2/skip-times"


def is_opening_enabled() -> bool:
    return getattr(config, "REMOVE_OPENING", True)


def _try_aniskip_by_id(mal_id, episode: int) -> dict | None:
    """
    Запрашивает таймкоды напрямую по MAL/Shikimori ID.
    Возвращает dict{start, end, found} или None при ошибке.
    """
    try:
        url = f"{ANISKIP_API}/{mal_id}/{episode}?types[]=op"
        resp = requests.get(url, timeout=8)
        if resp.status_code != 200:
            return None
        data = resp.json()
        if not data.get("found"):
            return None
        results = data.get("results", [])
        if not results:
            return None
        op = results[0]
        interval = op.get("interval") or {}
        start = interval.get("startTime")
        end = interval.get("endTime")
        if start is None or end is None:
            log.warning(f"AniSkip: interval fields missing in response: {op}")
            return None
        log.info(f"AniSkip HIT | id={mal_id} ep={episode} | {start:.1f}s – {end:.1f}s")
        return {"start": start, "end": end, "found": True}
    except Exception as e:
        log.warning(f"AniSkip request error (id={mal_id}): {e}")
        return None


def get_opening_timings(anime_title: str, episode: int,
                        mal_id=None, original_title: str = None) -> dict:
    """
    Получает таймкоды опенинга через AniSkip API v2.
    Shikimori ID == MAL ID для подавляющего большинства аниме.
    """
    cache_key = f"aniskip:{mal_id}:{episode}"
    cached = search_cache.get_aniskip_cache(cache_key)
    if cached is not None:
        log.info(f"AniSkip CACHE HIT | {anime_title} ep{episode}")
        return cached

    result = {"found": False}

    if mal_id:
        found = _try_aniskip_by_id(mal_id, episode)
        if found:
            search_cache.set_aniskip_cache(cache_key, found)
            return found

    log.info(f"AniSkip: no timings for {anime_title!r} ep{episode} (mal_id={mal_id})")
    search_cache.set_aniskip_cache(cache_key, result)
    return result


def remove_opening_aniskip(video_path: str, anime_title: str, episode: int,
                           mal_id=None, original_title: str = None) -> str:
    """
    Вырезает опенинг из видео используя таймкоды AniSkip.
    Возвращает путь к обработанному файлу (или исходному при ошибке).
    """
    if not is_opening_enabled():
        return video_path

    timings = get_opening_timings(anime_title, episode, mal_id, original_title)
    if not timings.get("found"):
        return video_path

    start = timings["start"]
    end = timings["end"]
    log.info(f"Cutting opening: {start:.1f}s – {end:.1f}s | {anime_title} ep{episode}")

    try:
        output_path = video_path.replace(".mp4", "_noop.mp4")

        if start < 5.0:
            cmd = [
                "ffmpeg", "-y",
                "-ss", f"{end:.3f}",
                "-i", video_path,
                "-c", "copy",
                "-avoid_negative_ts", "make_zero",
                "-threads", "0",
                output_path,
            ]
        else:
            cmd = [
                "ffmpeg", "-y",
                "-i", video_path,
                "-filter_complex",
                (f"[0:v]trim=0:{start:.3f},setpts=PTS-STARTPTS[v1];"
                 f"[0:a]atrim=0:{start:.3f},asetpts=PTS-STARTPTS[a1];"
                 f"[0:v]trim={end:.3f},setpts=PTS-STARTPTS[v2];"
                 f"[0:a]atrim={end:.3f},asetpts=PTS-STARTPTS[a2];"
                 f"[v1][a1][v2][a2]concat=n=2:v=1:a=1[vout][aout]"),
                "-map", "[vout]", "-map", "[aout]",
                "-movflags", "+faststart",
                "-threads", "0",
                output_path,
            ]

        result = subprocess.run(cmd, capture_output=True, timeout=300)
        if result.returncode != 0:
            log.error(f"FFMPEG cut error: {result.stderr.decode(errors='replace')[-500:]}")
            return video_path

        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            original_size = os.path.getsize(video_path)
            new_size = os.path.getsize(output_path)
            if new_size < original_size * 0.2:
                log.warning("Trimmed file suspiciously small, keeping original")
                os.remove(output_path)
                return video_path
            os.remove(video_path)
            os.rename(output_path, video_path)
            log.info(f"Opening removed: {anime_title} ep{episode}")

    except subprocess.TimeoutExpired:
        log.error("FFMPEG opening cut TIMEOUT")
    except Exception as e:
        log.error(f"Opening removal error: {e}")

    return video_path


# ============================================
# СКЛЕЙКА СЕЗОНА С ГЛАВАМИ
# ============================================

def get_video_duration_sec(path: str) -> float:
    """Длительность видео в секундах через ffprobe."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json",
             "-show_format", path],
            capture_output=True, timeout=30,
        )
        data = json.loads(result.stdout)
        return float(data["format"]["duration"])
    except Exception as e:
        log.warning(f"ffprobe duration error: {e}")
        return 0.0


def concat_with_chapters(
    episodes: list[tuple[int, str]],
    output_path: str,
    anime_title: str = "",
) -> bool:
    """
    Склеивает список MP4-файлов в один с встроенными главами.

    episodes    — [(episode_number, mp4_path), ...]
    output_path — путь к итоговому файлу
    Возвращает True при успехе.
    """
    if not episodes:
        return False

    concat_file = meta_file = concat_tmp = None
    try:
        # ── 1. Получаем длительности ────────────────────────
        durations: list[float] = []
        for ep_num, path in episodes:
            d = get_video_duration_sec(path)
            durations.append(d)
            log.info(f"ep{ep_num}: {d:.1f}s")

        # ── 2. concat-list ──────────────────────────────────
        cfd, concat_file = tempfile.mkstemp(suffix="_list.txt")
        with os.fdopen(cfd, "w") as f:
            for _, path in episodes:
                safe = path.replace("'", "'\\''")
                f.write(f"file '{safe}'\n")

        # ── 3. ffmetadata с главами ─────────────────────────
        mfd, meta_file = tempfile.mkstemp(suffix="_meta.txt")
        with os.fdopen(mfd, "w", encoding="utf-8") as f:
            f.write(";FFMETADATA1\n")
            if anime_title:
                f.write(f"title={anime_title}\n")
            f.write("\n")
            cursor_ms = 0
            for (ep_num, _), dur in zip(episodes, durations):
                end_ms = cursor_ms + max(1, int(dur * 1000))
                f.write("[CHAPTER]\n")
                f.write("TIMEBASE=1/1000\n")
                f.write(f"START={cursor_ms}\n")
                f.write(f"END={end_ms}\n")
                f.write(f"title=Серия {ep_num}\n\n")
                cursor_ms = end_ms

        # ── 4. Склейка (stream copy) ────────────────────────
        tfd, concat_tmp = tempfile.mkstemp(suffix="_raw.mp4")
        os.close(tfd)
        r1 = subprocess.run([
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0",
            "-i", concat_file,
            "-c", "copy",
            "-movflags", "+faststart",
            "-threads", "0",
            concat_tmp,
        ], capture_output=True, timeout=7200)

        if r1.returncode != 0:
            log.error(f"CONCAT err: {r1.stderr.decode(errors='replace')[-800:]}")
            return False

        # ── 5. Встраиваем главы ─────────────────────────────
        r2 = subprocess.run([
            "ffmpeg", "-y",
            "-i", concat_tmp,
            "-i", meta_file,
            "-map_metadata", "1",
            "-codec", "copy",
            "-movflags", "+faststart",
            output_path,
        ], capture_output=True, timeout=600)

        if r2.returncode != 0:
            log.error(f"CHAPTERS err: {r2.stderr.decode(errors='replace')[-800:]}")
            return False

        size_mb = os.path.getsize(output_path) / (1024 * 1024)
        log.info(f"CONCAT DONE | {len(episodes)} eps | {size_mb:.1f} MB")
        return size_mb > 0

    except subprocess.TimeoutExpired:
        log.error("concat_with_chapters TIMEOUT")
        return False
    except Exception as e:
        log.exception(f"concat_with_chapters ERROR: {e}")
        return False
    finally:
        for p in [concat_file, meta_file, concat_tmp]:
            if p and os.path.exists(p):
                try:
                    os.unlink(p)
                except Exception:
                    pass
