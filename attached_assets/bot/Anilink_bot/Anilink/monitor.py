import asyncio
import time
from typing import Dict, Optional
from dataclasses import dataclass
from datetime import datetime

@dataclass
class DownloadProgress:
    """Данные о текущей загрузке"""
    user_id: int
    episode_title: str
    total_size: int
    downloaded: int
    speed: float  # MB/s
    percent: float
    eta: int  # seconds
    status: str  # "downloading", "converting", "uploading", "done", "error"
    last_update: float
    
class DownloadMonitor:
    """Мониторинг загрузок в реальном времени"""
    
    def __init__(self):
        self.active_downloads: Dict[int, DownloadProgress] = {}
        self.bot = None  # будет установлен из main.py
        
    def set_bot(self, bot):
        """Установка экземпляра бота"""
        self.bot = bot
        
    def start_monitoring(self, user_id: int, episode_title: str, total_size: int):
        """Начать мониторинг загрузки"""
        self.active_downloads[user_id] = DownloadProgress(
            user_id=user_id,
            episode_title=episode_title,
            total_size=total_size,
            downloaded=0,
            speed=0.0,
            percent=0.0,
            eta=0,
            status="downloading",
            last_update=time.time()
        )
        # Запускаем фоновую задачу обновлений
        asyncio.create_task(self._update_loop(user_id))
        
    def update_progress(self, user_id: int, downloaded: int, speed: float, eta: int):
        """Обновить прогресс загрузки"""
        if user_id in self.active_downloads:
            prog = self.active_downloads[user_id]
            prog.downloaded = downloaded
            prog.speed = speed
            prog.eta = eta
            prog.percent = (downloaded / prog.total_size) * 100 if prog.total_size > 0 else 0
            prog.last_update = time.time()
            
    def set_status(self, user_id: int, status: str):
        """Сменить статус (converting, uploading, etc)"""
        if user_id in self.active_downloads:
            self.active_downloads[user_id].status = status
            
    def finish_download(self, user_id: int):
        """Завершить мониторинг"""
        if user_id in self.active_downloads:
            self.active_downloads[user_id].status = "done"
            # Удаляем через 5 секунд
            asyncio.create_task(self._delayed_cleanup(user_id))
            
    async def _delayed_cleanup(self, user_id: int, delay: int = 5):
        await asyncio.sleep(delay)
        self.active_downloads.pop(user_id, None)
        
    async def _update_loop(self, user_id: int):
        """Фоновое обновление сообщения"""
        if not self.bot:
            return
            
        # Отправляем начальное сообщение
        message = await self.bot.send_message(
            user_id,
            self._format_progress(user_id)
        )
        
        # Обновляем каждую секунду
        while user_id in self.active_downloads:
            prog = self.active_downloads[user_id]
            if prog.status in ["done", "error"]:
                # Финальное сообщение
                await self.bot.edit_message_text(
                    self._format_progress(user_id),
                    user_id,
                    message.message_id
                )
                break
                
            await self.bot.edit_message_text(
                self._format_progress(user_id),
                user_id,
                message.message_id
            )
            await asyncio.sleep(1)
            
    def _format_progress(self, user_id: int) -> str:
        """Форматирование прогресса для отправки"""
        prog = self.active_downloads[user_id]
        
        # Прогресс-бар (20 символов)
        filled = int(prog.percent / 5)
        bar = "█" * filled + "░" * (20 - filled)
        
        # Форматирование размера
        downloaded_mb = prog.downloaded / (1024 * 1024)
        total_mb = prog.total_size / (1024 * 1024)
        
        # Статус эмодзи
        status_emoji = {
            "downloading": "📥",
            "converting": "🔄",
            "uploading": "📤",
            "done": "✅",
            "error": "❌"
        }.get(prog.status, "⏳")
        
        status_text = {
            "downloading": "Загрузка",
            "converting": "Конвертация",
            "uploading": "Загрузка в VK",
            "done": "Готово!",
            "error": "Ошибка"
        }.get(prog.status, "Ожидание")
        
        if prog.status == "done":
            return f"✅ {prog.episode_title}\n\nСтатус: Завершено!\nВидео отправлено в чат."
            
        if prog.status == "error":
            return f"❌ {prog.episode_title}\n\nОшибка при загрузке. Попробуйте позже."
            
        return f"""
{status_emoji} **{prog.episode_title}**

Статус: **{status_text}**
`{bar}` {prog.percent:.1f}%

📦 {downloaded_mb:.1f} MB / {total_mb:.1f} MB
⚡ Скорость: {prog.speed:.2f} MB/s
⏱ Осталось: {self._format_time(prog.eta)}
        """
        
    def _format_time(self, seconds: int) -> str:
        """Форматирование времени"""
        if seconds <= 0:
            return "менее секунды"
        mins = seconds // 60
        secs = seconds % 60
        if mins > 0:
            return f"{mins} мин {secs} сек"
        return f"{secs} сек"
        
# Глобальный экземпляр
monitor = DownloadMonitor()