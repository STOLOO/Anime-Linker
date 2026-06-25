import { Switch, Route, Router as WouterRouter } from "wouter";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "@/components/ui/toaster";
import { VkUserProvider } from "@/hooks/use-vk-user";
import NotFound from "@/pages/not-found";
import Home from "@/pages/Home";
import Search from "@/pages/Search";
import AnimeDetail from "@/pages/AnimeDetail";
import Watch from "@/pages/Watch";
import Favorites from "@/pages/Favorites";
import History from "@/pages/History";
import Subscriptions from "@/pages/Subscriptions";
import BottomNav from "@/components/BottomNav";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 1000 * 60 * 2,
    },
  },
});

function Router() {
  return (
    <div className="app-shell">
      <div className="page-content">
        <Switch>
          <Route path="/" component={Home} />
          <Route path="/search" component={Search} />
          <Route path="/anime/:id" component={AnimeDetail} />
          <Route path="/watch/:id" component={Watch} />
          <Route path="/favorites" component={Favorites} />
          <Route path="/history" component={History} />
          <Route path="/subscriptions" component={Subscriptions} />
          <Route component={NotFound} />
        </Switch>
      </div>
      <BottomNav />
    </div>
  );
}

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <VkUserProvider>
        <WouterRouter base={import.meta.env.BASE_URL.replace(/\/$/, "")}>
          <Router />
        </WouterRouter>
        <Toaster />
      </VkUserProvider>
    </QueryClientProvider>
  );
}

export default App;
