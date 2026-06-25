"""
notifier.py — фоновый сервис проверки новых серий для подписчиков.

Запускается в отдельном потоке при старте бота.
Каждые CHECK_INTERVAL секунд проверяет активные подписки
и отправляет уведомления если появилась новая серия.
"""

import time
import threading
import random

from logger import log

# CHECK_INTERVAL — как часто проверять (в секундах). 15 минут по умолчанию.
CHECK_INTERVAL = 900


class NewEpisodeNotifier:
    def __init__(self, vk_api, send_fn, parser, keyboards_mod, db_mod):
        self.vk = vk_api
        self.send = send_fn
        self.parser = parser
        self.kb = keyboards_mod
        self.db = db_mod
        self._stop_event = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(
            target=self._run_loop,
            name="notifier",
            daemon=True,
        )
        self._thread.start()
        log.info(f"🔔 Notifier started (interval={CHECK_INTERVAL}s)")

    def stop(self):
        self._stop_event.set()

    def _run_loop(self):
        # Первый прогон через 2 минуты после старта
        self._stop_event.wait(120)
        while not self._stop_event.is_set():
            try:
                self._check_all()
            except Exception as e:
                log.exception(f"Notifier loop error: {e}")
            self._stop_event.wait(CHECK_INTERVAL)

    def _check_all(self):
        subs = self.db.get_all_active_subscriptions()
        if not subs:
            return

        log.info(f"🔔 Notifier checking {len(subs)} subscriptions")

        # Группируем по shikimori_id чтобы не запрашивать один тайтл много раз
        by_anime: dict[str, list] = {}
        for s in subs:
            sid = s["shikimori_id"]
            by_anime.setdefault(sid, []).append(s)

        for sid, sub_list in by_anime.items():
            if self._stop_event.is_set():
                break
            try:
                self._check_anime(sid, sub_list)
            except Exception as e:
                log.warning(f"Notifier check error for {sid}: {e}")
            # Пауза чтобы не DDoS'ить API
            time.sleep(random.uniform(1.5, 3.0))

    def _check_anime(self, shikimori_id: str, sub_list: list):
        # Получаем актуальный список серий через парсер
        # Группируем по translation_id чтобы один запрос покрыл нескольких подписчиков
        by_translation: dict[str, list] = {}
        for s in sub_list:
            by_translation.setdefault(s["translation_id"], []).append(s)

        for translation_id, users in by_translation.items():
            try:
                # Запрашиваем количество серий для этой озвучки
                voices = self.parser.get_voices(shikimori_id, episode=1,
                                               title=sub.get("title", ""),
                                               original_title="")
                if not voices:
                    continue

                # Находим нужную озвучку
                current_ep_count = 0
                for v in voices:
                    if str(v.get("translation_id", "")) == str(translation_id):
                        current_ep_count = int(v.get("episodes_count") or 0)
                        break

                if current_ep_count <= 0:
                    continue

                # Проверяем каждого подписчика
                for sub in users:
                    last_known = int(sub["last_known_episode"])
                    if current_ep_count > last_known:
                        # Появились новые серии!
                        new_eps = list(range(last_known + 1, current_ep_count + 1))
                        self._notify_user(sub, new_eps, current_ep_count)
                        self.db.update_subscription_episode(sub["id"], current_ep_count)
                        self.db.log_notification_sent(sub["user_id"], shikimori_id, current_ep_count)

            except Exception as e:
                log.warning(f"Check translation {translation_id} for {shikimori_id}: {e}")

    def _notify_user(self, sub: dict, new_episodes: list, total: int):
        user_id = sub["user_id"]
        title = sub["title"]
        voice = sub["voice_label"]
        sid = sub["shikimori_id"]
        tid = sub["translation_id"]
        quality = sub.get("quality", 720)

        if len(new_episodes) == 1:
            ep_text = f"вышла {new_episodes[0]}-я серия"
        elif len(new_episodes) <= 3:
            ep_text = f"вышли серии: {', '.join(str(e) for e in new_episodes)}"
        else:
            ep_text = f"вышло {len(new_episodes)} новых серий (до {new_episodes[-1]}-й)"

        text = (
            f"🔔 Новая серия!\n\n"
            f"🎌 {title}\n"
            f"🎙 {voice}\n"
            f"📺 {ep_text}\n\n"
            f"Нажми «Смотреть» чтобы запустить последнюю серию!"
        )

        keyboard = self.kb.make_new_episode_keyboard(sid, new_episodes[-1], tid)

        try:
            self.send(user_id, text, keyboard=keyboard)
            log.info(f"🔔 Notified user={user_id} | {title} | episodes: {new_episodes}")
        except Exception as e:
            log.warning(f"Failed to notify user={user_id}: {e}")
