"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Loader2,
  MapPin,
  Minus,
  Plus,
  ShoppingBag,
  Sparkles,
  Trash2,
} from "lucide-react";
import { VegTypeBadge } from "@/components/menu/DietBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, cartApi, orderApi, profileApi } from "@/lib/api/client";
import { useCartStore } from "@/stores/cartStore";
import { emitSync, useAutoSync } from "@/lib/utils/liveSync";
import { formatDateTime, formatINR } from "@/lib/utils/format";
import type { OrderPreviewResponse, OrderResponse, UserProfile } from "@/types/api";

export default function CartPage() {
  const router = useRouter();
  const { cart, loading, refresh, setCart } = useCartStore();

  const [busyItemId, setBusyItemId] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);
  const [deliveryAddress, setDeliveryAddress] = useState("");
  const [preview, setPreview] = useState<OrderPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [highValueChecked, setHighValueChecked] = useState(false);
  const [placing, setPlacing] = useState(false);
  const [placedOrder, setPlacedOrder] = useState<OrderResponse | null>(null);
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void refresh();
    profileApi.get().then(setProfile).catch(() => {});
  }, [refresh]);

  useAutoSync(["profile"], () => {
    profileApi.get().then(setProfile).catch(() => {});
  });

  function invalidateLocalPreview() {
    setPreview(null);
    setHighValueChecked(false);
  }

  async function handleUpdateQty(itemId: string, nextQty: number) {
    setError(null);
    setBusyItemId(itemId);
    try {
      const updated =
        nextQty <= 0
          ? await cartApi.removeItem(itemId)
          : await cartApi.updateItem(itemId, nextQty);
      setCart(updated);
      emitSync("cart", { notifySelf: false });
      invalidateLocalPreview();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update cart item.");
    } finally {
      setBusyItemId(null);
    }
  }

  async function handleClearCart() {
    setError(null);
    setClearing(true);
    try {
      const updated = await cartApi.clear();
      setCart(updated);
      emitSync("cart", { notifySelf: false });
      invalidateLocalPreview();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to clear cart.");
    } finally {
      setClearing(false);
    }
  }

  async function handlePreviewOrder() {
    setError(null);
    setPreviewLoading(true);
    try {
      const res = await orderApi.preview(
        deliveryAddress.trim() ? { delivery_address: deliveryAddress.trim() } : {},
      );
      setPreview(res);
      setHighValueChecked(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to preview order.");
      setPreview(null);
    } finally {
      setPreviewLoading(false);
    }
  }

  async function handlePlaceOrder() {
    if (!preview) return;
    if (preview.requires_high_value_confirm && !highValueChecked) {
      setError("Please explicitly confirm the high-value order (> ₹2,000) before placing.");
      return;
    }

    setError(null);
    setPlacing(true);
    try {
      const order = await orderApi.place({
        confirmation_id: preview.confirmation_id,
        high_value_confirmed: preview.requires_high_value_confirm ? highValueChecked : false,
      });
      setPlacedOrder(order);
      setPreview(null);
      setHighValueChecked(false);
      await refresh();
      emitSync("cart", { notifySelf: false });
      emitSync("orders", { notifySelf: false });
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Failed to place order.";
      setError(msg);
      if (
        err instanceof ApiError &&
        ["confirmation_expired", "confirmation_invalidated", "price_changed", "confirmation_consumed"].includes(
          err.code,
        )
      ) {
        invalidateLocalPreview();
      }
    } finally {
      setPlacing(false);
    }
  }

  if (placedOrder) {
    return (
      <Card className="mx-auto max-w-2xl p-8 text-center space-y-5">
        <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-emerald-100 text-emerald-700">
          <CheckCircle2 className="h-8 w-8" aria-hidden="true" />
        </div>
        <div className="space-y-1">
          <Badge variant="success">Order {placedOrder.status}</Badge>
          <h1 className="font-display text-2xl font-extrabold text-zinc-900">
            Order confirmed!
          </h1>
          <p className="text-sm text-zinc-600">
            Order number: <strong className="text-zinc-900">{placedOrder.order_number}</strong>
          </p>
          <p className="text-xs text-zinc-400">Order ID: {placedOrder.id}</p>
        </div>

        <div className="rounded-2xl border border-stone-200 bg-stone-50/70 p-4 text-left text-sm space-y-2">
          <div className="flex justify-between">
            <span className="text-zinc-600">Restaurant</span>
            <span className="font-semibold text-zinc-900">{placedOrder.restaurant_name || placedOrder.restaurant_id}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-zinc-600">Final total</span>
            <span className="font-bold text-zinc-900">{formatINR(placedOrder.total_amount)}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-zinc-600">Estimated delivery</span>
            <span className="font-medium text-zinc-900">{placedOrder.eta_minutes} min</span>
          </div>
          <div className="flex justify-between">
            <span className="text-zinc-600">Placed at</span>
            <span className="text-zinc-700">{formatDateTime(placedOrder.created_at)}</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-center gap-3">
          <Button onClick={() => router.push("/orders")}>Track order</Button>
          <Link href="/discover">
            <Button variant="outline">Browse more restaurants</Button>
          </Link>
        </div>
      </Card>
    );
  }

  if (loading && !cart) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-44" />
        <Skeleton className="h-64 rounded-2xl" />
      </div>
    );
  }

  if (!cart || cart.items.length === 0) {
    return (
      <Card className="mx-auto max-w-xl p-10 text-center space-y-4">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-orange-50 text-orange-600">
          <ShoppingBag className="h-6 w-6" aria-hidden="true" />
        </div>
        <h1 className="font-display text-xl font-bold text-zinc-900">Your cart is empty</h1>
        <p className="text-sm text-zinc-500">
          Add safe dishes from any open restaurant or ask Genie to build a meal for you.
        </p>
        <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
          <Link href="/chat">
            <Button>
              <Sparkles className="h-4 w-4" aria-hidden="true" />
              Order with Genie
            </Button>
          </Link>
          <Link href="/discover">
            <Button variant="outline">Discover restaurants</Button>
          </Link>
        </div>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-2xl font-bold text-zinc-900 sm:text-3xl">Your cart</h1>
          <p className="mt-1 text-sm text-zinc-500">
            Ordering from{" "}
            <Link
              href={`/discover/${encodeURIComponent(cart.restaurant_id || "")}`}
              className="font-semibold text-orange-600 hover:underline"
            >
              {cart.restaurant_name || cart.restaurant_id}
            </Link>{" "}
            · Cart v{cart.version}
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={handleClearCart} disabled={clearing}>
          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
          Clear cart
        </Button>
      </div>

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-700"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Line Items */}
        <div className="space-y-3 lg:col-span-2">
          {cart.items.map((item) => {
            const busy = busyItemId === item.id;
            return (
              <Card key={item.id} className="flex flex-col justify-between gap-4 p-4 sm:flex-row sm:items-center">
                <div className="space-y-1.5">
                  <VegTypeBadge vegType={item.veg_type} jainFriendly={item.jain_friendly} />
                  <h3 className="font-display text-base font-bold text-zinc-900">
                    {item.dish_name}
                  </h3>
                  <p className="text-xs text-zinc-500">
                    {formatINR(item.unit_price)} each · {item.prep_minutes} min prep
                  </p>
                </div>

                <div className="flex items-center justify-between gap-4 sm:justify-end">
                  <div className="inline-flex items-center rounded-xl border border-stone-200 bg-stone-50">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleUpdateQty(item.id, item.quantity - 1)}
                      className="flex h-8 w-8 items-center justify-center text-zinc-700 hover:text-zinc-900 cursor-pointer disabled:opacity-40"
                      aria-label={`Decrease quantity of ${item.dish_name}`}
                    >
                      <Minus className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                    <span className="min-w-8 text-center text-sm font-semibold text-zinc-900">
                      {busy ? <Loader2 className="mx-auto h-3.5 w-3.5 animate-spin" /> : item.quantity}
                    </span>
                    <button
                      type="button"
                      disabled={busy || item.quantity >= 50}
                      onClick={() => handleUpdateQty(item.id, item.quantity + 1)}
                      className="flex h-8 w-8 items-center justify-center text-zinc-700 hover:text-zinc-900 cursor-pointer disabled:opacity-40"
                      aria-label={`Increase quantity of ${item.dish_name}`}
                    >
                      <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>

                  <p className="min-w-20 text-right font-display text-base font-bold text-zinc-900">
                    {formatINR(item.line_total)}
                  </p>
                </div>
              </Card>
            );
          })}

          <Card className="p-4 space-y-2">
            <label htmlFor="delivery-address" className="block text-xs font-semibold text-zinc-700">
              Delivery address override (optional)
            </label>
            <Input
              id="delivery-address"
              placeholder="Leave blank to use saved profile address or city-centroid fallback"
              value={deliveryAddress}
              onChange={(e) => {
                setDeliveryAddress(e.target.value);
                invalidateLocalPreview();
              }}
            />
          </Card>
        </div>

        {/* Summary & Explicit Preview / Placement */}
        <div className="space-y-4">
          <Card className="p-5 space-y-4">
            <h2 className="font-display text-lg font-bold text-zinc-900">
              {preview ? "Order preview" : "Estimated summary"}
            </h2>

            <div className="space-y-2 text-sm">
              <div className="flex justify-between text-zinc-600">
                <span>
                  Subtotal ({cart.item_count} {cart.item_count === 1 ? "item" : "items"})
                </span>
                <span className="font-medium text-zinc-900">
                  {formatINR(preview ? preview.subtotal_amount : cart.subtotal_amount)}
                </span>
              </div>
              <div className="flex justify-between text-zinc-600">
                <span>Delivery fee</span>
                <span className="font-medium text-zinc-900">
                  {formatINR(preview ? preview.delivery_fee : cart.delivery_fee)}
                </span>
              </div>
              <div className="flex justify-between text-zinc-600">
                <span>GST (5%)</span>
                <span className="font-medium text-zinc-900">
                  {formatINR(preview ? preview.tax_amount : cart.tax_amount)}
                </span>
              </div>
              <div className="flex justify-between border-t border-stone-200 pt-3 text-base font-bold text-zinc-900">
                <span>Total</span>
                <span>{formatINR(preview ? preview.total_amount : cart.estimated_total)}</span>
              </div>
            </div>

            {(() => {
              const budgetNum = profile?.default_budget != null ? Number(profile.default_budget) : 0;
              if (!Number.isFinite(budgetNum) || budgetNum <= 0) return null;
              const currentTotal = Number(preview ? preview.total_amount : cart.estimated_total);
              const pct = Math.min(100, Math.round((currentTotal / budgetNum) * 100));
              const over = currentTotal > budgetNum;
              const near = !over && pct >= 85;
              return (
                <div
                  className={`space-y-1.5 rounded-xl border p-3 text-xs ${
                    over
                      ? "border-red-200 bg-red-50/70 text-red-800"
                      : near
                        ? "border-amber-200 bg-amber-50/70 text-amber-900"
                        : "border-emerald-200 bg-emerald-50/60 text-emerald-900"
                  }`}
                >
                  <div className="flex items-center justify-between font-medium">
                    <span>Budget tracker</span>
                    <span>
                      {formatINR(currentTotal)} / {formatINR(budgetNum)}
                    </span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/80">
                    <div
                      className={`h-full rounded-full transition-all ${
                        over ? "bg-red-500" : near ? "bg-amber-500" : "bg-emerald-500"
                      }`}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                  {over && (
                    <p className="text-[11px]">
                      Over your default budget by {formatINR(currentTotal - budgetNum)} (includes delivery &amp; 5% GST).
                    </p>
                  )}
                </div>
              );
            })()}

            {preview && (
              <div className="space-y-2.5 rounded-xl border border-stone-200 bg-stone-50 p-3.5 text-xs text-zinc-600">
                <p className="inline-flex items-center gap-1.5 font-medium text-zinc-800">
                  <Clock className="h-3.5 w-3.5 text-orange-600" aria-hidden="true" />
                  Estimated delivery: {preview.eta_minutes} min
                </p>
                <p className="inline-flex items-center gap-1.5">
                  <MapPin className="h-3.5 w-3.5 text-zinc-500" aria-hidden="true" />
                  {preview.delivery_address ||
                    (preview.delivery_source === "eval_city_centroid"
                      ? "Deterministic city-centroid fallback"
                      : "Saved profile coordinates")}
                </p>
                <p className="text-[11px] text-zinc-500">
                  Confirmation expires: {formatDateTime(preview.expires_at)}
                </p>
              </div>
            )}

            {preview && preview.warnings.length > 0 && (
              <div className="space-y-1.5 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                {preview.warnings.map((w, i) => (
                  <p key={i} className="flex items-start gap-1.5">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>{w}</span>
                  </p>
                ))}
              </div>
            )}

            {preview?.requires_high_value_confirm && (
              <label className="flex items-start gap-2.5 rounded-xl border border-orange-300 bg-orange-50 p-3 text-xs text-orange-950 cursor-pointer">
                <input
                  type="checkbox"
                  checked={highValueChecked}
                  onChange={(e) => setHighValueChecked(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded accent-orange-600"
                />
                <span>
                  I explicitly confirm placing this high-value order exceeding{" "}
                  <strong>₹2,000</strong> ({formatINR(preview.total_amount)}).
                </span>
              </label>
            )}

            {!preview ? (
              <Button
                className="w-full"
                size="lg"
                onClick={handlePreviewOrder}
                disabled={previewLoading}
              >
                {previewLoading ? (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  "Preview order"
                )}
              </Button>
            ) : (
              <div className="space-y-2">
                <Button
                  className="w-full"
                  size="lg"
                  onClick={handlePlaceOrder}
                  disabled={
                    placing ||
                    (preview.requires_high_value_confirm && !highValueChecked)
                  }
                >
                  {placing ? (
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  ) : (
                    `Confirm & place order (${formatINR(preview.total_amount)})`
                  )}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="w-full"
                  onClick={invalidateLocalPreview}
                  disabled={placing}
                >
                  Cancel preview
                </Button>
              </div>
            )}

            <p className="text-center text-[11px] text-zinc-400">
              All totals and diet/allergen checks are revalidated by the backend.
            </p>
          </Card>

          <Link href="/chat" className="block">
            <Button variant="soft" className="w-full">
              <Sparkles className="h-4 w-4" aria-hidden="true" />
              Need help deciding? Ask Genie
            </Button>
          </Link>
        </div>
      </div>
    </div>
  );
}
