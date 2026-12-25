"use client";

import { create } from "zustand";
import { cartApi } from "@/lib/api/client";
import type { CartResponse } from "@/types/api";

interface CartState {
  cart: CartResponse | null;
  loading: boolean;
  error: string | null;
  refresh: (options?: { silent?: boolean }) => Promise<CartResponse | null>;
  setCart: (cart: CartResponse | null) => void;
  reset: () => void;
}

export const useCartStore = create<CartState>((set) => ({
  cart: null,
  loading: false,
  error: null,
  refresh: async (options) => {
    const silent = options?.silent === true;
    if (!silent) {
      set({ loading: true, error: null });
    }
    try {
      const cart = await cartApi.get();
      set({ cart, loading: false, error: null });
      return cart;
    } catch (err) {
      if (silent) {
        return null;
      }
      set({
        loading: false,
        error: err instanceof Error ? err.message : "Failed to load cart.",
      });
      return null;
    }
  },
  setCart: (cart) => set({ cart, error: null }),
  reset: () => set({ cart: null, loading: false, error: null }),
}));
