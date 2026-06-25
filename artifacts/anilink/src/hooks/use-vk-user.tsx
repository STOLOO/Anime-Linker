import { useState, useEffect, createContext, useContext, ReactNode } from 'react';
import bridge from '@vkontakte/vk-bridge';

type VkUserContextType = {
  userId: string | null;
  isLoading: boolean;
};

const VkUserContext = createContext<VkUserContextType>({ userId: null, isLoading: true });

export const VkUserProvider = ({ children }: { children: ReactNode }) => {
  const [userId, setUserId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    const initVk = async () => {
      try {
        await bridge.send('VKWebAppInit');
        const userInfo = await bridge.send('VKWebAppGetUserInfo');
        setUserId(String(userInfo.id));
      } catch (error) {
        console.error('VK Bridge init failed, using fallback user', error);
        setUserId('demo_user');
      } finally {
        setIsLoading(false);
      }
    };

    initVk();
  }, []);

  return (
    <VkUserContext.Provider value={{ userId, isLoading }}>
      {children}
    </VkUserContext.Provider>
  );
};

export const useVkUser = () => useContext(VkUserContext);
