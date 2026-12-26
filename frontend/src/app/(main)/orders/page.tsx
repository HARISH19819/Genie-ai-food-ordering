"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Loader2,
  Package,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, orderApi } from "@/lib/api/client";
import { useCartStore } from "@/stores/cartStore";
import { emitSync, useAutoSync } from "@/lib/utils/liveSync";
import { formatAllergenLabel, formatDateTime, formatINR } from "@/lib/utils/format";
import type { OrderResponse, OrderStatus } from "@/types/api";

const LIFECYCLE_STEPS: OrderStatus[] = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
];

const CANCEL_WINDOW_MINUTES = 15;

function getCancellationInfo(order: OrderResponse, nowMs: number) {
  const cancellableStatus = order.status === "PLACED" || order.status === "ACCEPTED";
  if (!cancellableStatus) {
    return { showRow: false, canCancel: false, isExpired: false, minutesLeft: 0 };
  }
  const createdMs = new Date(order.created_at).getTime();
  if (Number.isNaN(createdMs)) {
    return { showRow: true, canCancel: true, isExpired: false, minutesLeft: 0 };
  }
  const remainingMs = createdMs + CANCEL_WINDOW_MINUTES * 60_000 - nowMs;
  if (remainingMs <= 0) {
    return { showRow: true, canCancel: false, isExpired: true, minutesLeft: 0 };
  }
  return {
    showRow: true,
    canCancel: true,
    isExpired: false,
    minutesLeft: Math.max(1, Math.ceil(remainingMs / 60_000)),
  };
}

function statusBadgeVariant(status: OrderStatus) {
  if (status === "DELIVERED") return "success";
  if (status === "CANCELLED") return "danger";
  if (status === "PLACED" || status === "ACCEPTED") return "brand";
  return "warning";
}

function buildSafetyReceipt(order: OrderResponse): string {
  if (!order.items.length) return "Snapshot verified";
  const allJain = order.items.every((i) => i.jain_friendly_snapshot);
  const allVeg = order.items.every((i) => i.veg_type_snapshot === "veg");
  const dietLabel = allJain ? "Jain-friendly" : allVeg ? "Veg" : "Mixed diet";
  const present = new Set<string>();
  for (const item of order.items) {
    for (const a of item.allergens_snapshot || []) {
      present.add(a.toLowerCase());
    }
  }
  const freeNote =
    present.size === 0
      ? "Allergen-free snapshot"
      : `Contains: ${Array.from(present).map(formatAllergenLabel).join(", ")}`;
  return `${dietLabel} · ${freeNote}`;
}

export default function OrdersPage() {
  const router = useRouter();
  const setCart = useCartStore((s) => s.setCart);
  const [orders, setOrders] = useState<OrderResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [reorderingId, setReorderingId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);

  const loadOrders = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const res = await orderApi.list({ page: 1, page_size: 20, sort: "newest" });
      setOrders(res.items);
    } catch (err) {
      if (!silent) {
        setError(err instanceof Error ? err.message : "Failed to load orders.");
      }
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadOrders();
  }, [loadOrders]);

  // Auto-sync orders on tab focus, cross-tab order events, and every 30s
  // ONLY while the tab is visible and an active order exists (free-tier friendly).
  const hasActiveOrder = orders.some(
    (o) => o.status !== "DELIVERED" && o.status !== "CANCELLED",
  );
  useAutoSync(
    ["orders"],
    () => {
      void loadOrders(true);
    },
    {
      pollIntervalMs: hasActiveOrder ? 30_000 : undefined,
      focusCooldownMs: 10_000,
    },
  );

  async function handleCancel(orderId: string) {
    setFeedback(null);
    setCancellingId(orderId);
    try {
      const updated = await orderApi.cancel(orderId, "Cancelled by user from Orders page.");
      setOrders((prev) => prev.map((o) => (o.id === orderId ? updated : o)));
      emitSync("orders", { notifySelf: false });
    } catch (err) {
      setFeedback(
        err instanceof ApiError ? err.message : "Unable to cancel this order.",
      );
    } finally {
      setCancellingId(null);
    }
  }

  async function handleReorder(orderId: string) {
    setFeedback(null);
    setReorderingId(orderId);
    try {
      const res = await orderApi.reorder(orderId, false);
      setCart(res.cart);
      emitSync("cart", { notifySelf: false });
      if (res.skipped.length > 0) {
        const names = res.skipped.map((s) => `${s.dish_name} (${s.reason})`).join("; ");
        setFeedback(`Added ${res.added_count} item(s). Skipped: ${names}`);
      } else {
        router.push("/cart");
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "cross_restaurant_cart_conflict") {
        setFeedback(
          "Your cart has items from another restaurant. Clear your cart first to reorder this meal.",
        );
      } else {
        setFeedback(
          err instanceof ApiError ? err.message : "Unable to reorder right now.",
        );
      }
    } finally {
      setReorderingId(null);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-2xl font-bold text-zinc-900 sm:text-3xl">My orders</h1>
          <p className="mt-1 text-sm text-zinc-500">
            Simulated lifecycle status tracking (no live driver GPS).
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={() => void loadOrders()} disabled={loading}>
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
          Refresh
        </Button>
      </div>

      {feedback && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{feedback}</span>
        </div>
      )}

      {loading ? (
        <div className="space-y-4">
          <Skeleton className="h-44 rounded-2xl" />
          <Skeleton className="h-44 rounded-2xl" />
        </div>
      ) : error ? (
        <Card className="p-8 text-center">
          <p className="text-sm text-red-700">{error}</p>
          <Button variant="outline" onClick={() => void loadOrders()} className="mt-4">
            Retry
          </Button>
        </Card>
      ) : orders.length === 0 ? (
        <Card className="mx-auto max-w-xl p-10 text-center space-y-4">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-stone-100 text-zinc-500">
            <Package className="h-6 w-6" aria-hidden="true" />
          </div>
          <h2 className="font-display text-lg font-bold text-zinc-900">No orders yet</h2>
          <p className="text-sm text-zinc-500">
            Once you confirm an order preview, you can track its lifecycle here.
          </p>
          <Link href="/discover" className="inline-block">
            <Button>Browse restaurants</Button>
          </Link>
        </Card>
      ) : (
        <div className="space-y-5">
          {orders.map((order) => {
            const stepIndex = LIFECYCLE_STEPS.indexOf(order.status);
            const cancelInfo = getCancellationInfo(order, nowMs);
            return (
              <Card key={order.id} className="p-5 sm:p-6 space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-display text-base font-bold text-zinc-900">
                        {order.restaurant_name || order.restaurant_id}
                      </span>
                      <Badge variant={statusBadgeVariant(order.status)}>
                        {order.status.replace(/_/g, " ")}
                      </Badge>
                    </div>
                    <p className="text-xs text-zinc-500">
                      #{order.order_number} · Placed {formatDateTime(order.created_at)}
                    </p>
                  </div>

                  <div className="text-right">
                    <p className="font-display text-lg font-bold text-zinc-900">
                      {formatINR(order.total_amount)}
                    </p>
                    <p className="inline-flex items-center gap-1 text-xs text-zinc-500">
                      <Clock className="h-3 w-3" aria-hidden="true" />
                      {order.status === "DELIVERED"
                        ? "Delivered (simulated)"
                        : order.status === "CANCELLED"
                          ? "Cancelled"
                          : `${order.eta_minutes} min est.`}
                    </p>
                  </div>
                </div>

                {/* Lifecycle Stepper */}
                {order.status !== "CANCELLED" && (
                  <div className="grid grid-cols-5 gap-1.5 pt-1">
                    {LIFECYCLE_STEPS.map((step, idx) => {
                      const done = idx <= stepIndex;
                      return (
                        <div key={step} className="space-y-1">
                          <div
                            className={`h-1.5 rounded-full ${
                              done ? "bg-orange-600" : "bg-stone-200"
                            }`}
                          />
                          <p
                            className={`text-[10px] font-medium truncate ${
                              done ? "text-orange-700" : "text-zinc-400"
                            }`}
                          >
                            {step.replace(/_/g, " ")}
                          </p>
                        </div>
                      );
                    })}
                  </div>
                )}

                {/* Safety Receipt Badge */}
                <div className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50/70 px-3 py-1 text-[11px] font-medium text-emerald-800">
                  <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-emerald-600" aria-hidden="true" />
                  <span>{buildSafetyReceipt(order)}</span>
                </div>

                {/* Items */}
                <div className="rounded-xl border border-stone-100 bg-stone-50/60 p-3 text-xs space-y-1">
                  {order.items.map((item) => (
                    <div key={item.id} className="flex justify-between gap-2 text-zinc-700">
                      <span>
                        {item.quantity} × {item.dish_name_snapshot}
                      </span>
                      <span className="font-medium">{formatINR(item.line_total)}</span>
                    </div>
                  ))}
                </div>

                {/* Status Events */}
                <div className="space-y-1.5">
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                    Status history (simulated)
                  </p>
                  <div className="space-y-1">
                    {order.status_events.map((ev) => (
                      <div key={ev.id} className="flex items-center justify-between text-xs text-zinc-600">
                        <span className="inline-flex items-center gap-1.5">
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
                          <strong>{ev.to_status.replace(/_/g, " ")}</strong>
                          {ev.note ? ` — ${ev.note}` : ""}
                        </span>
                        <span className="text-[11px] text-zinc-400">
                          {formatDateTime(ev.created_at)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-stone-100 pt-3">
                  <p className="text-xs text-zinc-500">
                    {cancelInfo.showRow
                      ? cancelInfo.isExpired
                        ? `Cancellation is not available now (${CANCEL_WINDOW_MINUTES}-minute cancellation window has expired).`
                        : cancelInfo.minutesLeft > 0
                          ? `Cancellable for ~${cancelInfo.minutesLeft} min (${CANCEL_WINDOW_MINUTES} min limit).`
                          : `Cancellable within ${CANCEL_WINDOW_MINUTES} min of placing.`
                      : "Order re-validates live prices, hours & diet on reorder."}
                  </p>
                  <div className="flex items-center gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={reorderingId === order.id}
                      onClick={() => handleReorder(order.id)}
                    >
                      {reorderingId === order.id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                      ) : (
                        <>
                          <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                          Reorder
                        </>
                      )}
                    </Button>
                    {cancelInfo.showRow && cancelInfo.canCancel && (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={cancellingId === order.id}
                        onClick={() => handleCancel(order.id)}
                      >
                        {cancellingId === order.id ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                        ) : (
                          "Cancel order"
                        )}
                      </Button>
                    )}
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
