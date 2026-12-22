"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Compass,
  LogOut,
  Package,
  ShoppingBag,
  Sparkles,
  User,
} from "lucide-react";
import { GenieLogo } from "@/components/layout/GenieLogo";
import { useAuthStore } from "@/stores/authStore";
import { useCartStore } from "@/stores/cartStore";
import { cn } from "@/lib/utils/cn";

const NAV_ITEMS = [
  { href: "/discover", label: "Discover", icon: Compass },
  { href: "/chat", label: "AI Genie", icon: Sparkles, highlight: true },
  { href: "/cart", label: "Cart", icon: ShoppingBag },
  { href: "/orders", label: "Orders", icon: Package },
  { href: "/profile", label: "Profile", icon: User },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, logout } = useAuthStore();
  const itemCount = useCartStore((s) => s.cart?.item_count ?? 0);
  const resetCart = useCartStore((s) => s.reset);

  async function handleLogout() {
    await logout();
    resetCart();
    router.replace("/login");
  }

  return (
    <div className="flex min-h-screen flex-col bg-[#FAF9F6]">
      {/* Desktop & Mobile Top Header */}
      <header className="sticky top-0 z-40 border-b border-stone-200/80 bg-white/90 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
          <Link href="/" className="focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-orange-500/40 rounded-xl">
            <GenieLogo />
          </Link>

          <nav aria-label="Main navigation" className="hidden items-center gap-1 md:flex">
            {NAV_ITEMS.map(({ href, label, icon: Icon, highlight }) => {
              const active = pathname === href || pathname.startsWith(`${href}/`);
              return (
                <Link
                  key={href}
                  href={href}
                  className={cn(
                    "relative inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-sm font-medium transition-colors",
                    active
                      ? highlight
                        ? "bg-orange-600 text-white shadow-sm"
                        : "bg-stone-100 text-zinc-900"
                      : highlight
                        ? "bg-orange-50 text-orange-700 hover:bg-orange-100"
                        : "text-zinc-600 hover:bg-stone-100 hover:text-zinc-900",
                  )}
                >
                  <Icon className="h-4 w-4" aria-hidden="true" />
                  <span>{label}</span>
                  {href === "/cart" && itemCount > 0 && (
                    <span className="ml-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-orange-600 px-1.5 text-[11px] font-semibold text-white">
                      {itemCount}
                    </span>
                  )}
                </Link>
              );
            })}
          </nav>

          <div className="flex items-center gap-3">
            {user && (
              <div className="hidden text-right sm:block">
                <p className="text-xs font-semibold text-zinc-900 leading-tight">
                  {user.full_name || (user.is_eval_user ? "Evaluation Session" : "Account")}
                </p>
                <p className="text-[11px] text-zinc-500 leading-tight">
                  {user.email || (user.is_eval_user ? "Demo profile" : "Signed in")}
                </p>
              </div>
            )}
            <button
              type="button"
              onClick={handleLogout}
              className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-stone-200 bg-white px-3 text-xs font-medium text-zinc-700 transition-colors hover:bg-stone-50 cursor-pointer"
              aria-label="Sign out"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="hidden sm:inline">Sign out</span>
            </button>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 pb-24 sm:px-6 md:pb-10 lg:px-8">
        {children}
      </main>

      {/* Mobile Bottom Navigation */}
      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-0 bottom-0 z-40 border-t border-stone-200 bg-white/95 backdrop-blur-md md:hidden"
      >
        <div className="grid grid-cols-5">
          {NAV_ITEMS.map(({ href, label, icon: Icon, highlight }) => {
            const active = pathname === href || pathname.startsWith(`${href}/`);
            return (
              <Link
                key={href}
                href={href}
                className={cn(
                  "relative flex flex-col items-center justify-center gap-1 py-2.5 text-[11px] font-medium transition-colors",
                  active
                    ? "text-orange-600"
                    : highlight
                      ? "text-orange-500"
                      : "text-zinc-500",
                )}
              >
                <span className="relative">
                  <Icon className="h-5 w-5" aria-hidden="true" />
                  {href === "/cart" && itemCount > 0 && (
                    <span className="absolute -right-2 -top-1.5 inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-orange-600 px-1 text-[10px] font-semibold text-white">
                      {itemCount}
                    </span>
                  )}
                </span>
                <span>{label === "AI Genie" ? "Genie" : label}</span>
              </Link>
            );
          })}
        </div>
      </nav>
    </div>
  );
}
