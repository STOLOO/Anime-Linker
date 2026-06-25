#!/usr/bin/env python3
import time
import logging
import sys
import vk_api
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType

# ТОКЕН ГРУППЫ (бот)
VK_TOKEN = "vk1.a.i5bUnEcicw2d5KQTEBrLrlSVkR3OZJaSUtp-7DVdShYku48zvKnfGoa9FVWPxC8HZ4VXU6VzP6kKat-rFejlrXBdwFeiwyXIUSkoNUZMhDtJJ-7VOsmjQMaa8ki3GxDTTISj7JsgB7kd4UlApSxuPn_nsG4C-l6SaJaTDeqPJguDovo4xaBjadGpZh9bx3wMyveI25427wptrejmsGszNA"
GROUP_ID = 239591719

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
log = logging.getLogger("auto_approve")

def main():
    log.info("🚀 Auto-approve started")
    
    try:
        vk_session = vk_api.VkApi(token=VK_TOKEN)
        vk = vk_session.get_api()
        
        # Проверяем доступ
        vk.groups.getById(group_id=str(GROUP_ID))
        log.info(f"✅ Connected to group {GROUP_ID}")
        
        # Создаем LongPoll
        longpoll = VkBotLongPoll(vk_session, GROUP_ID)
        log.info("✅ LongPoll started - listening for join requests")
        
        for event in longpoll.listen():
            if event.type == VkBotEventType.GROUP_JOIN_REQUEST:
                user_id = event.object.user_id
                log.info(f"📩 New join request from user {user_id}")
                
                try:
                    vk.groups.approveRequest(group_id=GROUP_ID, user_id=user_id)
                    log.info(f"✅ Accepted user {user_id}")
                except Exception as e:
                    log.error(f"❌ Failed to accept {user_id}: {e}")
                    
    except KeyboardInterrupt:
        log.info("👋 Stopped by user")
    except Exception as e:
        log.error(f"❌ Fatal error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
