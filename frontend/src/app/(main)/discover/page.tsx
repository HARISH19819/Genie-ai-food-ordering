"use client";

import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ChevronLeft, ChevronRight, Search, SlidersHorizontal, Users } from "lucide-react";
import { RestaurantCard } from "@/components/restaurant/RestaurantCard";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { profileApi, restaurantApi } from "@/lib/api/client";
import { useAutoSync } from "@/lib/utils/liveSync";
import { SUPPORTED_CITIES, SUPPORTED_CUISINES } from "@/lib/utils/format";
import type { RestaurantListResponse } from "@/types/api";

function DiscoverContent() {
  const searchParams = useSearchParams();

  const initialCityParam = searchParams.get("city");
  const [city, setCity] = useState(initialCityParam || "");
  const [profileReady, setProfileReady] = useState(Boolean(initialCityParam));
  const [cuisine, setCuisine] = useState(searchParams.get("cuisine") || "");
  const [search, setSearch] = useState(searchParams.get("search") || "");
  const [minRating, setMinRating] = useState("");
  const [maxPriceBand, setMaxPriceBand] = useState("");
  const [maxEta, setMaxEta] = useState("");
  const [isVeg, setIsVeg] = useState(false);
  const [sortBy, setSortBy] = useState<"rating" | "price" | "eta">("rating");
  const [page, setPage] = useState(1);

  const [data, setData] = useState<RestaurantListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const cityRef = useRef(city);
  cityRef.current = city;

  const loadRestaurants = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const res = await restaurantApi.list({
        city: city || undefined,
        cuisine: cuisine || undefined,
        search: search.trim() || undefined,
        min_rating: minRating ? Number(minRating) : undefined,
        max_price_band: maxPriceBand ? Number(maxPriceBand) : undefined,
        max_eta: maxEta ? Number(maxEta) : undefined,
        is_veg: isVeg ? true : undefined,
        sort_by: sortBy,
        page,
        page_size: 12,
      });
      setData(res);
    } catch (err) {
      if (!silent) {
        setError(err instanceof Error ? err.message : "Unable to load restaurants.");
      }
    } finally {
      if (!silent) setLoading(false);
    }
  }, [city, cuisine, search, minRating, maxPriceBand, maxEta, isVeg, sortBy, page]);

  useEffect(() => {
    if (profileReady) return;
    let active = true;
    profileApi
      .get()
      .then((profile) => {
        if (active && profile.city) {
          setCity(profile.city);
        }
      })
      .catch(() => {
        // Fallback to all cities if profile fetch fails.
      })
      .finally(() => {
        if (active) setProfileReady(true);
      });
    return () => {
      active = false;
    };
  }, [profileReady]);

  useEffect(() => {
    if (!profileReady) return;
    void loadRestaurants();
  }, [profileReady, loadRestaurants]);

  // Keep open/closed status & delivery availability fresh on focus, profile changes, and 60s visible polling.
  useAutoSync(
    ["profile"],
    (reason) => {
      if (reason === "profile" && !initialCityParam) {
        profileApi
          .get()
          .then((profile) => {
            if (profile.city && profile.city !== cityRef.current) {
              setCity(profile.city);
              setPage(1);
            } else {
              void loadRestaurants(true);
            }
          })
          .catch(() => {
            void loadRestaurants(true);
          });
        return;
      }
      void loadRestaurants(true);
    },
    { enabled: profileReady, pollIntervalMs: 60_000, focusCooldownMs: 15_000 },
  );

  function resetFilters() {
    setCity("");
    setCuisine("");
    setSearch("");
    setMinRating("");
    setMaxPriceBand("");
    setMaxEta("");
    setIsVeg(false);
    setSortBy("rating");
    setPage(1);
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-display text-2xl font-bold text-zinc-900 sm:text-3xl">
            Discover restaurants
          </h1>
          <p className="mt-1 text-sm text-zinc-500">
            Browse real catalog listings with live IST availability and Haversine ETA estimates.
          </p>
        </div>
        <Link href="/group">
          <Button variant="outline" size="sm">
            <Users className="h-4 w-4" aria-hidden="true" />
            Group orders
          </Button>
        </Link>
      </div>

      {/* Filters Card */}
      <Card className="p-4 sm:p-5">
        <div className="mb-3 flex items-center justify-between">
          <span className="inline-flex items-center gap-2 text-sm font-semibold text-zinc-800">
            <SlidersHorizontal className="h-4 w-4 text-orange-600" aria-hidden="true" />
            Filters
          </span>
          <button
            type="button"
            onClick={resetFilters}
            className="text-xs font-medium text-orange-600 hover:underline cursor-pointer"
          >
            Reset all
          </button>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="relative sm:col-span-2 lg:col-span-1">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-400"
              aria-hidden="true"
            />
            <Input
              placeholder="Search name or cuisine..."
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              className="pl-9"
              aria-label="Search restaurants"
            />
          </div>

          <Select
            aria-label="Filter by city"
            value={city}
            onChange={(e) => {
              setCity(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All cities</option>
            {SUPPORTED_CITIES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </Select>

          <Select
            aria-label="Filter by cuisine"
            value={cuisine}
            onChange={(e) => {
              setCuisine(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All cuisines</option>
            {SUPPORTED_CUISINES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </Select>

          <Select
            aria-label="Sort restaurants"
            value={sortBy}
            onChange={(e) => {
              setSortBy(e.target.value as "rating" | "price" | "eta");
              setPage(1);
            }}
          >
            <option value="rating">Sort: Highest rated</option>
            <option value="price">Sort: Lowest price band</option>
            <option value="eta">Sort: Fastest ETA</option>
          </Select>

          <Select
            aria-label="Minimum rating"
            value={minRating}
            onChange={(e) => {
              setMinRating(e.target.value);
              setPage(1);
            }}
          >
            <option value="">Any rating</option>
            <option value="4.5">4.5+ stars</option>
            <option value="4.0">4.0+ stars</option>
            <option value="3.5">3.5+ stars</option>
          </Select>

          <Select
            aria-label="Max price band"
            value={maxPriceBand}
            onChange={(e) => {
              setMaxPriceBand(e.target.value);
              setPage(1);
            }}
          >
            <option value="">Any price band</option>
            <option value="1">₹ Budget (1)</option>
            <option value="2">₹₹ Moderate (≤ 2)</option>
            <option value="3">₹₹₹ Upscale (≤ 3)</option>
          </Select>

          <Input
            type="number"
            min={5}
            max={180}
            placeholder="Max ETA (min)"
            aria-label="Maximum ETA in minutes"
            value={maxEta}
            onChange={(e) => {
              setMaxEta(e.target.value);
              setPage(1);
            }}
          />

          <label className="flex h-10 items-center gap-2 rounded-xl border border-stone-200 bg-white px-3 text-sm text-zinc-700 cursor-pointer">
            <input
              type="checkbox"
              checked={isVeg}
              onChange={(e) => {
                setIsVeg(e.target.checked);
                setPage(1);
              }}
              className="h-4 w-4 rounded accent-emerald-600"
            />
            <span>Veg options only</span>
          </label>
        </div>
      </Card>

      {/* Results */}
      {loading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="h-56 rounded-2xl" />
          ))}
        </div>
      ) : error ? (
        <Card className="p-8 text-center">
          <p className="text-sm text-red-700">{error}</p>
          <Button variant="outline" onClick={() => void loadRestaurants()} className="mt-4">
            Retry
          </Button>
        </Card>
      ) : !data || data.items.length === 0 ? (
        <Card className="p-10 text-center">
          <p className="text-sm font-medium text-zinc-700">No restaurants match your filters.</p>
          <p className="mt-1 text-xs text-zinc-500">Try widening your rating, ETA, or price band.</p>
          <Button variant="outline" onClick={resetFilters} className="mt-4">
            Clear filters
          </Button>
        </Card>
      ) : (
        <>
          <div className="flex items-center justify-between text-xs text-zinc-500">
            <span>
              Showing <strong>{data.items.length}</strong> of{" "}
              <strong>{data.meta.total}</strong> restaurants
            </span>
            <span>
              Page <strong>{data.page}</strong> of <strong>{Math.max(1, data.total_pages)}</strong>
            </span>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {data.items.map((r) => (
              <RestaurantCard key={r.id} restaurant={r} />
            ))}
          </div>

          {data.total_pages > 1 && (
            <div className="flex items-center justify-center gap-3 pt-2">
              <Button
                variant="outline"
                size="sm"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                Previous
              </Button>
              <span className="text-xs font-medium text-zinc-600">
                {data.page} / {data.total_pages}
              </span>
              <Button
                variant="outline"
                size="sm"
                disabled={page >= data.total_pages}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
                <ChevronRight className="h-4 w-4" aria-hidden="true" />
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default function DiscoverPage() {
  return (
    <Suspense
      fallback={
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="h-56 rounded-2xl" />
          ))}
        </div>
      }
    >
      <DiscoverContent />
    </Suspense>
  );
}
