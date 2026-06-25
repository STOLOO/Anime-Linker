import { useState, useEffect, createContext, useContext, ReactNode } from 'react';
import bridge from '@vkontakte/vk-bridge';

const ARCHIVE_GROUP_ID = 239591719;

type VkUserContextType = {
  userId: string | null;
  isLoading: boolean;
  isSubscribed: boolean;
};

const VkUserContext = createContext<VkUserContextType>({
  userId: null,
  isLoading: true,
  isSubscribed: false,
});

export const VkUserProvider = ({ children }: { children: ReactNode }) => {
  const [userId, setUserId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isSubscribed, setIsSubscribed] = useState(false);

  useEffect(() => {
    const initVk = async () => {
      try {
        await bridge.send('VKWebAppInit');
        const userInfo = await bridge.send('VKWebAppGetUserInfo');
        const uid = String(userInfo.id);
        setUserId(uid);

        try {
          const tokenRes = await bridge.send('VKWebAppGetAuthToken', {
            app_id: Number(import.meta.env.VITE_VK_APP_ID ?? 0),
            scope: 'groups',
          });
          if (tokenRes.access_token) {
            const memberRes = await bridge.send('VKWebAppCallAPIMethod', {
              method: 'groups.isMember',
              params: {
                group_id: String(ARCHIVE_GROUP_ID),
                user_id: userInfo.id,
                extended: '0',
                v: '5.199',
                access_token: tokenRes.access_token,
              },
            });
            setIsSubscribed(memberRes.response === 1);
          }
        } catch {
          setIsSubscribed(false);
        }
      } catch {
        setUserId('demo_user');
        setIsSubscribed(true);
      } finally {
        setIsLoading(false);
      }
    };

    initVk();
  }, []);

  return (
    <VkUserContext.Provider value={{ userId, isLoading, isSubscribed }}>
      {children}
    </VkUserContext.Provider>
  );
};

export const useVkUser = () => useContext(VkUserContext);
