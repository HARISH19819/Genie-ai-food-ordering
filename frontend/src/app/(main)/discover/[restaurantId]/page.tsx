"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Clock,
  Flame,
  Loader2,
  MapPin,
  Plus,
  ShoppingBag,
  Star,
  Users,
} from "lucide-react";
import { VegTypeBadge } from "@/components/menu/DietBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  ApiError,
  cartApi,
  getSafeAlternativesFromError,
  groupApi,
  restaurantApi,
} from "@/lib/api/client";
import { useCartStore } from "@/stores/cartStore";
import { emitSync, useAutoSync } from "@/lib/utils/liveSync";
import {
  formatAllergenLabel,
  formatINR,
  formatPriceBand,
  formatSpiceLabel,
  getOpensAtLabel,
} from "@/lib/utils/format";
import type { Dish, RestaurantMenuResponse } from "@/types/api";

export default function RestaurantMenuPage() {
  const params = useParams<{ restaurantId: string }>();
  const router = useRouter();
  const restaurantId = params.restaurantId;
  const setCart = useCartStore((s) => s.setCart);
  const [creatingGroup, setCreatingGroup] = useState(false);

  const [menu, setMenu] = useState<RestaurantMenuResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [vegFilter, setVegFilter] = useState<"" | "veg" | "egg" | "nonveg">("");
  const [jainOnly, setJainOnly] = useState(false);
  const [maxPrice, setMaxPrice] = useState("");
  const [maxSpice, setMaxSpice] = useState("");
  const [profileSafeOnly, setProfileSafeOnly] = useState(false);

  // Cart interaction feedback
  const [addingDishId, setAddingDishId] = useState<string | null>(null);
  const [addedDishId, setAddedDishId] = useState<string | null>(null);
  const [cartFeedback, setCartFeedback] = useState<{
    message: string;
    alternatives: Array<{ dish_id: string; name: string; price: string; veg_type: string; rating: string }>;
  } | null>(null);

  const loadMenu = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const res = await restaurantApi.menu(restaurantId, {
        veg_type: vegFilter || undefined,
        jain_only: jainOnly || undefined,
        max_price: maxPrice ? Number(maxPrice) : undefined,
        max_spice_level: maxSpice !== "" ? Number(maxSpice) : undefined,
        apply_profile_filters: profileSafeOnly || undefined,
      });
      setMenu(res);
    } catch (err) {
      if (!silent) {
        setError(err instanceof Error ? err.message : "Failed to load menu.");
      }
    } finally {
      if (!silent) setLoading(false);
    }
  }, [restaurantId, vegFilter, jainOnly, maxPrice, maxSpice, profileSafeOnly]);

  useEffect(() => {
    void loadMenu();
  }, [loadMenu]);

  // Silently refresh menu availability, open hours, and delivery eligibility while visible.
  useAutoSync(
    ["profile"],
    () => {
      void loadMenu(true);
    },
    { pollIntervalMs: 60_000, focusCooldownMs: 15_000 },
  );

  async function handleAddToCart(dish: Dish) {
    setCartFeedback(null);
    setAddingDishId(dish.id);
    try {
      const updated = await cartApi.addItem(dish.id, 1);
      setCart(updated);
      emitSync("cart", { notifySelf: false });
      setAddedDishId(dish.id);
      setTimeout(() => {
        setAddedDishId((curr) => (curr === dish.id ? null : curr));
      }, 1500);
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "Unable to add dish to cart.";
      const alternatives = getSafeAlternativesFromError(err);
      setCartFeedback({ message, alternatives });
    } finally {
      setAddingDishId(null);
    }
  }

  if (loading && !menu) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-36 rounded-3xl" />
        <div className="grid gap-4 md:grid-cols-2">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="h-32 rounded-2xl" />
          ))}
        </div>
      </div>
    );
  }

  if (error || !menu) {
    return (
      <Card className="p-10 text-center">
        <p className="text-sm font-medium text-red-700">{error || "Restaurant not found."}</p>
        <Link href="/discover" className="mt-4 inline-block">
          <Button variant="outline">Back to Discover</Button>
        </Link>
      </Card>
    );
  }

  const r = menu.restaurant;
  const isDeliverable = r.deliverable_to_user !== false;

  return (
    <div className="space-y-6">
      <Link
        href="/discover"
        className="inline-flex items-center gap-1.5 text-sm font-medium text-zinc-600 hover:text-zinc-900"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
        Back to restaurants
      </Link>

      {/* Restaurant Header */}
      <Card className="p-6 sm:p-8">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="brand">{r.cuisine}</Badge>
              {r.is_available ? (
                <Badge variant="success">Accepting orders</Badge>
              ) : (
                <Badge variant="danger">
                  {r.is_open ? "Outside open hours" : "Closed"}
                </Badge>
              )}
              <span className="text-xs text-zinc-500">ID: {r.id}</span>
            </div>
            <h1 className="font-display text-2xl font-extrabold text-zinc-900 sm:text-3xl">
              {r.name}
            </h1>
            <p className="max-w-2xl text-sm text-zinc-600">{r.description}</p>
            <div className="flex flex-wrap items-center gap-4 pt-1 text-xs text-zinc-500">
              <span className="inline-flex items-center gap-1">
                <MapPin className="h-3.5 w-3.5" aria-hidden="true" />
                {r.city} · {formatPriceBand(r.price_band)}
              </span>
              <span className="inline-flex items-center gap-1">
                <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                {!isDeliverable
                  ? "Out of delivery area"
                  : !r.is_available
                    ? getOpensAtLabel(r.open_hours, r.is_open)
                    : r.eta_minutes
                      ? `${r.eta_minutes} min est.`
                      : r.open_hours}
                {isDeliverable && r.is_available && r.distance_km != null ? ` (${r.distance_km} km)` : ""}
              </span>
              <span>Hours: {r.open_hours}</span>
            </div>
            {isDeliverable && r.is_available && (
              <div className="pt-2">
                <Button
                  size="sm"
                  variant="outline"
                  disabled={creatingGroup}
                  onClick={async () => {
                    setCreatingGroup(true);
                    try {
                      const g = await groupApi.create(r.id, `${r.name} Group Order`);
                      router.push(`/group/${encodeURIComponent(g.share_code)}`);
                    } catch (err) {
                      setCartFeedback({
                        message:
                          err instanceof ApiError ? err.message : "Could not start group order.",
                        alternatives: [],
                      });
                    } finally {
                      setCreatingGroup(false);
                    }
                  }}
                >
                  {creatingGroup ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  ) : (
                    <Users className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  Start Group Order
                </Button>
              </div>
            )}
          </div>

          <div className="flex items-center gap-3">
            <span className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-2 text-sm font-bold text-white">
              <Star className="h-4 w-4 fill-current" aria-hidden="true" />
              {Number(r.rating).toFixed(1)}
            </span>
          </div>
        </div>
      </Card>

      {/* Out-of-area delivery notice */}
      {!isDeliverable && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
          <p>
            This restaurant in <strong>{r.city}</strong> is outside your delivery area. Update your
            city in{" "}
            <Link href="/profile" className="font-semibold underline">
              Profile
            </Link>{" "}
            or browse restaurants in your city.
          </p>
        </div>
      )}

      {/* Guardrail / Rejection Alert */}
      {cartFeedback && (
        <div
          role="alert"
          className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900"
        >
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
            <div className="space-y-2 flex-1">
              <p className="font-semibold">{cartFeedback.message}</p>
              {cartFeedback.alternatives.length > 0 && (
                <div>
                  <p className="text-xs font-medium text-amber-800">Safe alternatives at this restaurant:</p>
                  <div className="mt-1.5 flex flex-wrap gap-2">
                    {cartFeedback.alternatives.map((alt) => (
                      <button
                        key={alt.dish_id}
                        type="button"
                        onClick={async () => {
                          const found = menu.dishes.find((d) => d.id === alt.dish_id);
                          if (found) await handleAddToCart(found);
                        }}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-xs font-medium text-zinc-800 hover:bg-amber-100 cursor-pointer"
                      >
                        <Plus className="h-3 w-3" aria-hidden="true" />
                        {alt.name} ({formatINR(alt.price)})
                      </button>
                    ))}
                  </div>
                </div>
              )}
              <button
                type="button"
                onClick={() => setCartFeedback(null)}
                className="text-xs font-semibold underline cursor-pointer"
              >
                Dismiss
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Menu Filters */}
      <Card className="p-4">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Select
            aria-label="Filter by veg type"
            value={vegFilter}
            onChange={(e) => setVegFilter(e.target.value as "" | "veg" | "egg" | "nonveg")}
          >
            <option value="">All types</option>
            <option value="veg">Veg only</option>
            <option value="egg">Egg only</option>
            <option value="nonveg">Non-veg only</option>
          </Select>

          <Input
            type="number"
            min={1}
            placeholder="Max price (INR)"
            aria-label="Maximum dish price"
            value={maxPrice}
            onChange={(e) => setMaxPrice(e.target.value)}
          />

          <Select
            aria-label="Maximum spice level"
            value={maxSpice}
            onChange={(e) => setMaxSpice(e.target.value)}
          >
            <option value="">Any spice level</option>
            <option value="0">0 — No spice</option>
            <option value="1">≤ 1 — Very mild</option>
            <option value="2">≤ 2 — Mild</option>
            <option value="3">≤ 3 — Medium</option>
            <option value="4">≤ 4 — Spicy</option>
            <option value="5">≤ 5 — Extra spicy</option>
          </Select>

          <label className="flex h-10 items-center gap-2 rounded-xl border border-stone-200 bg-white px-3 text-sm text-zinc-700 cursor-pointer">
            <input
              type="checkbox"
              checked={jainOnly}
              onChange={(e) => setJainOnly(e.target.checked)}
              className="h-4 w-4 rounded accent-violet-600"
            />
            <span>Jain-friendly</span>
          </label>

          <label className="flex h-10 items-center gap-2 rounded-xl border border-stone-200 bg-white px-3 text-sm text-zinc-700 cursor-pointer">
            <input
              type="checkbox"
              checked={profileSafeOnly}
              onChange={(e) => setProfileSafeOnly(e.target.checked)}
              className="h-4 w-4 rounded accent-emerald-600"
            />
            <span>Match my profile</span>
          </label>
        </div>

        {menu.filtered_out_count > 0 && (
          <p className="mt-2.5 text-xs text-zinc-500">
            Showing {menu.dishes.length} dishes ({menu.filtered_out_count} filtered out).
          </p>
        )}
      </Card>

      {/* Dishes Grid */}
      {menu.dishes.length === 0 ? (
        <Card className="p-10 text-center text-sm text-zinc-500">
          No dishes match your active filters.
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {menu.dishes.map((dish) => {
            const isAdding = addingDishId === dish.id;
            const isAdded = addedDishId === dish.id;
            return (
              <Card key={dish.id} className="flex flex-col justify-between gap-4 p-4">
                <div className="space-y-2">
                  <div className="flex items-start justify-between gap-3">
                    <div className="space-y-1.5">
                      <VegTypeBadge vegType={dish.veg_type} jainFriendly={dish.jain_friendly} />
                      <h3 className="font-display text-base font-bold text-zinc-900">
                        {dish.name}
                      </h3>
                      <p className="text-[11px] font-medium text-zinc-400">Dish ID: {dish.id}</p>
                    </div>
                    <div className="text-right shrink-0">
                      <p className="font-display text-lg font-bold text-zinc-900">
                        {formatINR(dish.price)}
                      </p>
                      <p className="inline-flex items-center gap-0.5 text-xs text-zinc-500">
                        <Star className="h-3 w-3 fill-amber-400 text-amber-400" aria-hidden="true" />
                        {Number(dish.rating).toFixed(1)}
                      </p>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-500">
                    <span className="inline-flex items-center gap-1">
                      <Clock className="h-3 w-3" aria-hidden="true" />
                      {dish.prep_minutes} min prep
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Flame className="h-3 w-3 text-orange-500" aria-hidden="true" />
                      {formatSpiceLabel(dish.spice_level)} ({dish.spice_level}/5)
                    </span>
                  </div>

                  {dish.allergens.length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-0.5">
                      {dish.allergens.map((a) => (
                        <Badge key={a} variant="warning">
                          Contains {formatAllergenLabel(a)}
                        </Badge>
                      ))}
                    </div>
                  )}
                </div>

                <div className="flex items-center justify-end border-t border-stone-100 pt-3">
                  {!isDeliverable ? (
                    <Badge variant="warning">Out of delivery area</Badge>
                  ) : dish.is_available ? (
                    <Button
                      size="sm"
                      variant={isAdded ? "secondary" : "default"}
                      disabled={isAdding}
                      onClick={() => handleAddToCart(dish)}
                    >
                      {isAdding ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                      ) : isAdded ? (
                        <>
                          <Check className="h-3.5 w-3.5" aria-hidden="true" />
                          Added
                        </>
                      ) : (
                        <>
                          <ShoppingBag className="h-3.5 w-3.5" aria-hidden="true" />
                          Add to cart
                        </>
                      )}
                    </Button>
                  ) : (
                    <Badge variant="neutral">Unavailable</Badge>
                  )}
                </div>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
