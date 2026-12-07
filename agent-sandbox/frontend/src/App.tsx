import { useCallback, useEffect, useState } from "react";
import {
  BrowserRouter,
  Navigate,
  Route,
  Routes,
  useLocation,
} from "react-router-dom";
import Sidebar from "./components/Sidebar";
import { ToastProvider, useToast } from "./components/Toast";
import { api, ApiError } from "./lib/api";
import { useTheme } from "./lib/useTheme";
import { safeGet, safeSet } from "./lib/storage";
import type { Me } from "./lib/types";
import Chat from "./pages/Chat";
import Files from "./pages/Files";
import Login from "./pages/Login";

function Shell() {
  const [me, setMe] = useState<Me | null>(null);
  const [authState, setAuthState] = useState<"checking" | "in" | "out">("checking");
  const [collapsed, setCollapsed] = useState(
    () => safeGet("as-sidebar") === "collapsed"
  );
  const [mobileOpen, setMobileOpen] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const { theme, toggle } = useTheme();
  const toast = useToast();
  const location = useLocation();

  const check = useCallback(async () => {
    try {
      const m = await api.me();
      setMe(m);
      setAuthState("in");
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        setAuthState("out");
      } else {
        // network/server trouble: say so, but do not pretend the token is wrong
        toast("Could not reach the server — retrying");
        setTimeout(check, 3000);
      }
    }
  }, [toast]);

  useEffect(() => {
    check();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    safeSet("as-sidebar", collapsed ? "collapsed" : "open");
  }, [collapsed]);

  // keep the sidebar intact but close the drawer on navigation (mobile)
  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname]);

  // a 401 anywhere sends you back to /login
  useEffect(() => {
    const orig = window.fetch;
    window.fetch = async (...args) => {
      const res = await orig(...args);
      if (res.status === 401 && !String(args[0]).includes("/api/login")) setAuthState("out");
      return res;
    };
    return () => {
      window.fetch = orig;
    };
  }, []);

  if (authState === "checking") {
    return (
      <div className="grid h-full place-items-center">
        <div className="flex flex-col items-center gap-3">
          <div className="h-8 w-8 animate-spin rounded-full border-2 border-ink-300 border-t-accent" />
          <p className="text-[12.5px] text-ink-500">Loading Agent-Sandbox…</p>
        </div>
      </div>
    );
  }

  if (authState === "out") {
    return (
      <Routes>
        <Route
          path="/login"
          element={
            <Login
              onAuthed={() => {
                setAuthState("in");
                check();
              }}
            />
          }
        />
        <Route
          path="*"
          element={
            <Navigate
              to="/login"
              replace
              state={{ from: location.pathname }}
            />
          }
        />
      </Routes>
    );
  }

  const bump = () => setRefreshKey((k) => k + 1);

  return (
    <div className="flex h-full min-h-0">
      <Sidebar
        me={me}
        theme={theme}
        onToggleTheme={toggle}
        collapsed={collapsed}
        onCollapse={setCollapsed}
        refreshKey={refreshKey}
        mobileOpen={mobileOpen}
        onMobileClose={() => setMobileOpen(false)}
        onLogout={async () => {
          await api.logout();
          setAuthState("out");
          setMe(null);
        }}
      />
      <main className="flex min-w-0 flex-1 flex-col">
        <Routes>
          <Route path="/" element={<Navigate to="/c/new" replace />} />
          <Route
            path="/c/:chatId"
            element={
              <Chat
                onRefreshChats={bump}
                openSidebar={() => setMobileOpen(true)}
                demo={!!me?.demo}
              />
            }
          />
          <Route
            path="/files"
            element={<Files openSidebar={() => setMobileOpen(true)} />}
          />
          <Route path="/login" element={<Navigate to="/c/new" replace />} />
          <Route path="*" element={<Navigate to="/c/new" replace />} />
        </Routes>
      </main>
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <ToastProvider>
        <Shell />
      </ToastProvider>
    </BrowserRouter>
  );
}
