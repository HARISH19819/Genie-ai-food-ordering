"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuthStore } from "@/stores/authStore";
import { useCartStore } from "@/stores/cartStore";
import { useAutoSync } from "@/lib/utils/liveSync";
import { Skeleton } from "@/components/ui/skeleton";

export function AuthGuard({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const { user, initialized, fetchMe } = useAuthStore();
  const refreshCart = useCartStore((s) => s.refresh);

  useEffect(() => {
    let active = true;
    async function verify() {
      const current = initialized ? user : await fetchMe();
      if (!active) return;
      if (!current) {
        router.replace("/login");
        return;
      }
      void refreshCart();
    }
    void verify();
    return () => {
      active = false;
    };
  }, [initialized, user, fetchMe, refreshCart, router]);

  useAutoSync(
    ["cart"],
    () => {
      void refreshCart({ silent: true });
    },
    { enabled: initialized && Boolean(user), focusCooldownMs: 10_000 },
  );

  if (!initialized || !user) {
    return (
      <div className="mx-auto max-w-5xl space-y-6 px-6 py-12">
        <Skeleton className="h-10 w-48" />
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Skeleton className="h-44 rounded-2xl" />
          <Skeleton className="h-44 rounded-2xl" />
          <Skeleton className="h-44 rounded-2xl" />
        </div>
      </div>
    );
  }

  return <>{children}</>;
}
