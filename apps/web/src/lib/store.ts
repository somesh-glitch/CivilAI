import { create } from "zustand";
import type { User } from "./types";

export type AppRoute =
  | { view: "dashboard" }
  | { view: "create-project" }
  | { view: "standards" }
  | { view: "project-detail"; projectId: string }
  | { view: "module"; moduleId: string };

export interface NotificationItem {
  id: string;
  kind: "info" | "success" | "warning" | "error";
  title: string;
  message: string;
  timestamp: string;
}

const TOKEN_STORAGE_KEY = "civilai_access_token";

function readInitialToken(): string | null {
  try {
    return window.sessionStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

interface AppState {
  token: string | null;
  user: User | null;
  route: AppRoute;
  activeProjectId: string | null;
  mobileNavOpen: boolean;
  notificationsOpen: boolean;
  notifications: NotificationItem[];
  setSession: (token: string, user: User) => void;
  setUser: (user: User | null) => void;
  clearSession: () => void;
  navigate: (route: AppRoute) => void;
  setActiveProjectId: (projectId: string | null) => void;
  setMobileNavOpen: (open: boolean) => void;
  setNotificationsOpen: (open: boolean) => void;
  notify: (kind: NotificationItem["kind"], title: string, message: string) => void;
  dismissNotification: (id: string) => void;
  clearNotifications: () => void;
}

export const useAppStore = create<AppState>((set) => ({
  token: readInitialToken(),
  user: null,
  route: { view: "dashboard" },
  activeProjectId: null,
  mobileNavOpen: false,
  notificationsOpen: false,
  notifications: [],

  setSession: (token, user) => {
    try {
      window.sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    } catch {
      // session storage unavailable
    }
    set({ token, user });
  },

  setUser: (user) => set({ user }),

  clearSession: () => {
    try {
      window.sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    } catch {
      // session storage unavailable
    }
    set({ token: null, user: null, activeProjectId: null, route: { view: "dashboard" } });
  },

  navigate: (route) =>
    set((state) => ({
      route,
      mobileNavOpen: false,
      activeProjectId: route.view === "project-detail" ? route.projectId : state.activeProjectId,
    })),

  setActiveProjectId: (activeProjectId) => set({ activeProjectId }),
  setMobileNavOpen: (mobileNavOpen) => set({ mobileNavOpen }),
  setNotificationsOpen: (notificationsOpen) => set({ notificationsOpen }),

  notify: (kind, title, message) =>
    set((state) => ({
      notifications: [
        {
          id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          kind,
          title,
          message,
          timestamp: new Date().toLocaleTimeString(),
        },
        ...state.notifications,
      ].slice(0, 20),
    })),

  dismissNotification: (id) =>
    set((state) => ({
      notifications: state.notifications.filter((n) => n.id !== id),
    })),

  clearNotifications: () => set({ notifications: [] }),
}));
