"use client";

import { create } from "zustand";
import { ApiError, authApi } from "@/lib/api/client";
import type { AuthUser } from "@/types/api";

interface AuthState {
  user: AuthUser | null;
  initialized: boolean;
  loading: boolean;
  fetchMe: () => Promise<AuthUser | null>;
  setUser: (user: AuthUser | null) => void;
  logout: () => Promise<void>;
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  initialized: false,
  loading: false,
  fetchMe: async () => {
    set({ loading: true });
    try {
      const user = await authApi.me();
      set({ user, initialized: true, loading: false });
      return user;
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        set({ user: null, initialized: true, loading: false });
        return null;
      }
      set({ user: null, initialized: true, loading: false });
      return null;
    }
  },
  setUser: (user) => set({ user, initialized: true }),
  logout: async () => {
    try {
      await authApi.logout();
    } finally {
      set({ user: null, initialized: true });
    }
  },
}));
