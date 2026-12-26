"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import {
  AlertTriangle,
  Check,
  Copy,
  Loader2,
  Plus,
  ShoppingBag,
  Trash2,
  Users,
} from "lucide-react";
import { VegTypeBadge } from "@/components/menu/DietBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, groupApi, restaurantApi } from "@/lib/api/client";
import { useAuthStore } from "@/stores/authStore";
import { useCartStore } from "@/stores/cartStore";
import { emitSync, useAutoSync } from "@/lib/utils/liveSync";
import { extractGroupCode, formatINR } from "@/lib/utils/format";
import type { Dish, GroupOrderResponse } from "@/types/api";

export default function GroupOrderRoomPage() {
  const params = useParams<{ code: string }>();
  const router = useRouter();
  const rawCode = decodeURIComponent(params.code || "");
  const code = extractGroupCode(rawCode) ?? rawCode.trim().toUpperCase();
  const currentUserId = useAuthStore((s) => s.user?.id ?? null);
  const setCart = useCartStore((s) => s.setCart);

  const [group, setGroup] = useState<GroupOrderResponse | null>(null);
  const [dishes, setDishes] = useState<Dish[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copiedMode, setCopiedMode] = useState<"link" | "code" | null>(null);
  const [busyDishId, setBusyDishId] = useState<string | null>(null);
  const [checkingOut, setCheckingOut] = useState(false);
  const [skippedNotice, setSkippedNotice] = useState<string | null>(null);

  const loadGroup = useCallback(
    async (silent = false) => {
      if (!silent) {
        setLoading(true);
        setError(null);
      }
      try {
        const g = await groupApi.get(code);
        setGroup(g);
        if (!silent) {
          const menuRes = await restaurantApi.menu(g.restaurant_id);
          setDishes(menuRes.dishes);
        }
      } catch (err) {
        if (!silent) {
          if (err instanceof ApiError && err.status === 404) {
            setError(
              "Group order not found. Double-check the share code or ask the host to share a new link.",
            );
          } else {
            setError(err instanceof ApiError ? err.message : "Unable to load group order.");
          }
        }
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [code],
  );

  useEffect(() => {
    void loadGroup();
  }, [loadGroup]);

  // Live group cart sync every 15s while visible.
  useAutoSync(
    [],
    () => {
      void loadGroup(true);
    },
    { enabled: Boolean(group), pollIntervalMs: 15_000, focusCooldownMs: 5_000 },
  );

  async function handleCopy(mode: "link" | "code") {
    try {
      const value =
        mode === "link"
          ? `${window.location.origin}/group/${encodeURIComponent(group?.share_code ?? code)}`
          : (group?.share_code ?? code);
      await navigator.clipboard.writeText(value);
      setCopiedMode(mode);
      setTimeout(() => setCopiedMode(null), 2000);
    } catch {
      setCopiedMode(null);
    }
  }

  async function handleAddDish(dishId: string) {
    setError(null);
    setBusyDishId(dishId);
    try {
      const updated = await groupApi.addItem(code, dishId, 1);
      setGroup(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to add dish.");
    } finally {
      setBusyDishId(null);
    }
  }

  async function handleRemoveItem(itemId: string) {
    setError(null);
    try {
      const updated = await groupApi.removeItem(code, itemId);
      setGroup(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to remove item.");
    }
  }

  async function handleCheckout() {
    setError(null);
    setSkippedNotice(null);
    setCheckingOut(true);
    try {
      const res = await groupApi.checkout(code);
      setCart(res.cart);
      emitSync("cart", { notifySelf: false });
      if (res.skipped.length > 0) {
        const names = res.skipped
          .map((s) => `${s.dish_name} (${s.added_by_name}: ${s.reason})`)
          .join("; ");
        setSkippedNotice(
          `Loaded ${res.added_count} item(s) into your cart. Skipped due to your profile/availability: ${names}`,
        );
        return;
      }
      router.push("/cart");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load group into cart.");
    } finally {
      setCheckingOut(false);
    }
  }

  if (loading && !group) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-32 rounded-2xl" />
        <Skeleton className="h-64 rounded-2xl" />
      </div>
    );
  }

  if (!group) {
    return (
      <Card className="p-10 text-center space-y-4">
        <p className="text-sm font-medium text-red-700">{error || "Group order not found."}</p>
        <div className="flex flex-wrap items-center justify-center gap-3">
          <Link href="/group">
            <Button>Back to Group orders</Button>
          </Link>
          <Link href="/discover">
            <Button variant="outline">Back to Discover</Button>
          </Link>
        </div>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <Card className="p-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="brand">
              <Users className="mr-1 h-3 w-3" aria-hidden="true" />
              {group.share_code}
            </Badge>
            <Badge variant={group.status === "OPEN" ? "success" : "neutral"}>{group.status}</Badge>
            {group.requires_high_value_confirm && (
              <Badge variant="danger">&gt; ₹2,000 confirm req.</Badge>
            )}
          </div>
          <h1 className="font-display text-2xl font-bold text-zinc-900">{group.title}</h1>
          <p className="text-xs text-zinc-500">
            Hosted by <strong>{group.host_name}</strong> · Ordering from{" "}
            <strong>{group.restaurant_name}</strong> ({group.city})
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => handleCopy("code")}>
            {copiedMode === "code" ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
                Code copied
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                Copy code
              </>
            )}
          </Button>
          <Button variant="outline" size="sm" onClick={() => handleCopy("link")}>
            {copiedMode === "link" ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
                Link copied
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                Copy share link
              </>
            )}
          </Button>
        </div>
      </Card>

      {group.status !== "OPEN" && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-stone-200 bg-stone-50 p-3.5 text-xs text-zinc-700">
          <span>
            This group order has already been loaded into the host&apos;s cart and is no longer accepting new items.
          </span>
          {group.is_host && (
            <Link href="/cart">
              <Button size="sm" variant="outline">
                Go to Cart
              </Button>
            </Link>
          )}
        </div>
      )}

      {skippedNotice && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900">
          <span>{skippedNotice}</span>
          <Link href="/cart">
            <Button size="sm">Review Cart</Button>
          </Link>
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Menu picker */}
        <div className="space-y-3 lg:col-span-2">
          <h2 className="font-display text-lg font-bold text-zinc-900">
            Add your dishes (checked against your own diet &amp; allergens)
          </h2>
          <div className="grid gap-3 sm:grid-cols-2">
            {dishes.map((dish) => (
              <Card key={dish.id} className="flex flex-col justify-between gap-3 p-4">
                <div className="space-y-1.5">
                  <div className="flex items-start justify-between gap-2">
                    <VegTypeBadge vegType={dish.veg_type} jainFriendly={dish.jain_friendly} />
                    <span className="font-display text-sm font-bold text-zinc-900">
                      {formatINR(dish.price)}
                    </span>
                  </div>
                  <p className="text-sm font-semibold text-zinc-900">{dish.name}</p>
                </div>
                <Button
                  size="sm"
                  disabled={group.status !== "OPEN" || busyDishId === dish.id}
                  onClick={() => handleAddDish(dish.id)}
                >
                  {busyDishId === dish.id ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  ) : (
                    <>
                      <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                      Add to group
                    </>
                  )}
                </Button>
              </Card>
            ))}
          </div>
        </div>

        {/* Shared basket summary */}
        <Card className="h-fit p-5 space-y-4">
          <h2 className="font-display text-lg font-bold text-zinc-900">
            Shared basket ({group.item_count})
          </h2>

          {group.items.length === 0 ? (
            <p className="text-xs text-zinc-500">No items yet. Add the first dish!</p>
          ) : (
            <div className="space-y-2.5 text-xs">
              {group.items.map((item) => (
                <div
                  key={item.id}
                  className="flex items-start justify-between gap-2 rounded-xl border border-stone-100 bg-stone-50/70 p-2.5"
                >
                  <div>
                    <p className="font-semibold text-zinc-900">
                      {item.quantity} × {item.dish_name}
                    </p>
                    <p className="text-[11px] text-zinc-500">Added by {item.added_by_name}</p>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="font-medium">{formatINR(item.line_total)}</span>
                    {group.status === "OPEN" &&
                      (group.is_host || (currentUserId && item.added_by_user_id === currentUserId)) && (
                        <button
                          type="button"
                          onClick={() => handleRemoveItem(item.id)}
                          aria-label={`Remove ${item.dish_name}`}
                          className="rounded p-1 text-zinc-400 hover:bg-red-50 hover:text-red-600 cursor-pointer"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      )}
                  </div>
                </div>
              ))}
            </div>
          )}

          <div className="space-y-1.5 border-t border-stone-200 pt-3 text-sm">
            <div className="flex justify-between text-zinc-600">
              <span>Subtotal</span>
              <span>{formatINR(group.subtotal_amount)}</span>
            </div>
            <div className="flex justify-between text-zinc-600">
              <span>Delivery fee</span>
              <span>{formatINR(group.delivery_fee)}</span>
            </div>
            <div className="flex justify-between text-zinc-600">
              <span>GST (5%)</span>
              <span>{formatINR(group.tax_amount)}</span>
            </div>
            <div className="flex justify-between pt-2 text-base font-bold text-zinc-900">
              <span>Total</span>
              <span>{formatINR(group.total_amount)}</span>
            </div>
          </div>

          {group.is_host ? (
            <Button
              className="w-full"
              disabled={checkingOut || group.items.length === 0}
              onClick={handleCheckout}
            >
              {checkingOut ? (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <>
                  <ShoppingBag className="h-4 w-4" aria-hidden="true" />
                  Load into cart &amp; checkout
                </>
              )}
            </Button>
          ) : (
            <p className="text-center text-xs text-zinc-500">
              {group.status === "OPEN" ? (
                <>
                  Waiting for <strong>{group.host_name}</strong> to load &amp; confirm checkout.
                </>
              ) : (
                <>
                  Loaded into <strong>{group.host_name}&apos;s</strong> cart for final confirmation.
                </>
              )}
            </p>
          )}
        </Card>
      </div>
    </div>
  );
}
