#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import logging
import sys
import vk_api
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType

# ============================================
# НАСТРОЙКИ
# ============================================

# Используем ТОКЕН ГРУППЫ (бот)
VK_TOKEN = "vk1.a.i5bUnEcicw2d5KQTEBrLrlSVkR3OZJaSUtp-7DVdShYku48zvKnfGoa9FVWPxC8HZ4VXU6VzP6kKat-rFejlrXBdwFeiwyXIUSkoNUZMhDtJJ-7VOsmjQMaa8ki3GxDTTISj7JsgB7kd4UlApSxuPn_nsG4C-l6SaJaTDeqPJguDovo4xaBjadGpZh9bx3wMyveI25427wptrejmsGszNA"

# ID группы-архива
GROUP_ID = 239591719

# ============================================
# ЛОГГИРОВАНИЕ
# ============================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
log = logging.getLogger("auto_approve")

# ============================================
# ОСНОВНАЯ ЛОГИКА
# ============================================

class AutoApprover:
    def __init__(self, token, group_id):
        self.group_id = group_id
        self.token = token
        self.vk_session = None
        self.vk = None
        self.longpoll = None
        self._init_vk()
        log.info(f"✅ Auto-Approver initialized for group {group_id}")

    def _init_vk(self):
        """Инициализация VK с токеном группы"""
        try:
            self.vk_session = vk_api.VkApi(token=self.token)
            self.vk = self.vk_session.get_api()
            
            # Проверяем доступ к группе
            self.vk.groups.getById(group_id=str(self.group_id))
            log.info("✅ VK API initialized successfully")
            
            # Инициализируем LongPoll
            self.longpoll = VkBotLongPoll(self.vk_session, self.group_id)
            log.info("✅ LongPoll initialized")
            
        except Exception as e:
            log.error(f"❌ Failed to init VK API: {e}")
            raise

    def approve_request(self, user_id):
        """Принять заявку от пользователя"""
        try:
            self.vk.groups.approveRequest(
                group_id=self.group_id,
                user_id=user_id
            )
            log.info(f"✅ Accepted request from user {user_id}")
            return True
        except Exception as e:
            log.error(f"❌ Failed to accept {user_id}: {e}")
            return False

    def run_longpoll(self):
        """Запуск LongPoll для прослушивания заявок"""
        log.info("🔄 LongPoll mode started - listening for join requests...")
        log.info("📌 Бот будет автоматически принимать заявки на вступление")
        
        for event in self.longpoll.listen():
            try:
                if event.type == VkBotEventType.GROUP_JOIN_REQUEST:
                    user_id = event.object.user_id
                    log.info(f"📩 New join request from user {user_id}")
                    self.approve_request(user_id)
                    
                elif event.type == VkBotEventType.GROUP_JOIN:
                    user_id = event.object.user_id
                    log.info(f"👤 User {user_id} joined the group")
                    
            except Exception as e:
                log.error(f"❌ LongPoll error: {e}")

def main():
    try:
        approver = AutoApprover(VK_TOKEN, GROUP_ID)
        approver.run_longpoll()
            
    except KeyboardInterrupt:
        log.info("👋 Stopped by user")
    except Exception as e:
        log.error(f"💥 Fatal error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
