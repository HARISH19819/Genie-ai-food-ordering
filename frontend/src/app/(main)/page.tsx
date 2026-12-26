"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowRight,
  MessageSquareText,
  Search,
  ShieldCheck,
  Utensils,
} from "lucide-react";
import { RestaurantCard } from "@/components/restaurant/RestaurantCard";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { profileApi, restaurantApi } from "@/lib/api/client";
import { useAuthStore } from "@/stores/authStore";
import { SUPPORTED_CUISINES } from "@/lib/utils/format";
import type { RestaurantSummary, UserProfile } from "@/types/api";

export default function HomePage() {
  const router = useRouter();
  const [searchQuery, setSearchQuery] = useState("");
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [restaurants, setRestaurants] = useState<RestaurantSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function loadHome(isCancelled?: () => boolean) {
    if (!useAuthStore.getState().user) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const userProfile = await profileApi.get().catch(() => null);
      if (isCancelled?.() || !useAuthStore.getState().user) return;
      setProfile(userProfile);
      const list = await restaurantApi.list({
        city: userProfile?.city || undefined,
        sort_by: "rating",
        page: 1,
        page_size: 6,
      });
      if (isCancelled?.() || !useAuthStore.getState().user) return;
      setRestaurants(list.items);
    } catch (err) {
      if (isCancelled?.() || !useAuthStore.getState().user) return;
      setError(err instanceof Error ? err.message : "Failed to load restaurants.");
    } finally {
      if (!isCancelled?.()) {
        setLoading(false);
      }
    }
  }

  useEffect(() => {
    let cancelled = false;
    void loadHome(() => cancelled);
    return () => {
      cancelled = true;
    };
  }, []);

  function handleSearch(e: React.FormEvent) {
    e.preventDefault();
    const q = searchQuery.trim();
    router.push(q ? `/discover?search=${encodeURIComponent(q)}` : "/discover");
  }

  return (
    <div className="space-y-10">
      {/* Hero Section */}
      <section className="relative overflow-hidden rounded-3xl border border-orange-200/70 bg-gradient-to-br from-orange-50 via-white to-amber-50/70 p-6 sm:p-10">
        <div className="max-w-2xl space-y-5">
          <div className="inline-flex items-center gap-2 rounded-full border border-orange-200 bg-white px-3 py-1 text-xs font-semibold text-orange-700 shadow-xs">
            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
            Allergy-safe food ordering across 6 Indian cities
          </div>

          <h1 className="font-display text-3xl font-extrabold tracking-tight text-zinc-900 sm:text-5xl">
            Tell Genie what you&apos;re craving.
          </h1>
          <p className="text-base text-zinc-600 sm:text-lg">
            Discover real restaurants across 6 cities, filter dishes safely around your
            allergies, and confirm every order explicitly before checkout.
          </p>

          <form onSubmit={handleSearch} className="flex flex-col gap-2.5 sm:flex-row">
            <div className="relative flex-1">
              <Search
                className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-400"
                aria-hidden="true"
              />
              <Input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search restaurants or cuisines..."
                className="h-12 pl-10 text-base shadow-xs"
                aria-label="Search restaurants"
              />
            </div>
            <Button type="submit" size="lg" variant="secondary">
              Explore
            </Button>
            <Link href="/chat">
              <Button type="button" size="lg" className="w-full sm:w-auto">
                <MessageSquareText className="h-4 w-4" aria-hidden="true" />
                Ask Genie
              </Button>
            </Link>
          </form>

          {profile && (
            <div className="flex flex-wrap items-center gap-2 pt-1 text-xs text-zinc-600">
              <ShieldCheck className="h-4 w-4 text-emerald-600" aria-hidden="true" />
              <span>
                Active guardrails: <strong className="uppercase">{profile.diet}</strong> in{" "}
                <strong>{profile.city}</strong>
                {profile.allergens.length > 0
                  ? ` · avoiding ${profile.allergens.join(", ")}`
                  : " · no allergens set"}
              </span>
              <Link href="/profile" className="font-semibold text-orange-600 hover:underline">
                Edit
              </Link>
            </div>
          )}
        </div>
      </section>

      {/* Cuisine Categories */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="font-display text-lg font-bold text-zinc-900">Browse by cuisine</h2>
          <Link
            href="/discover"
            className="inline-flex items-center gap-1 text-xs font-semibold text-orange-600 hover:underline"
          >
            View all
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>
        <div className="flex flex-wrap gap-2">
          {SUPPORTED_CUISINES.map((cuisine) => (
            <Link
              key={cuisine}
              href={`/discover?cuisine=${encodeURIComponent(cuisine)}`}
              className="inline-flex items-center gap-1.5 rounded-full border border-stone-200 bg-white px-4 py-2 text-sm font-medium text-zinc-700 transition-colors hover:border-orange-300 hover:bg-orange-50 hover:text-orange-700"
            >
              <Utensils className="h-3.5 w-3.5 text-orange-500" aria-hidden="true" />
              {cuisine}
            </Link>
          ))}
        </div>
      </section>

      {/* Popular Restaurants */}
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="font-display text-xl font-bold text-zinc-900">
              Top rated{profile?.city ? ` in ${profile.city}` : ""}
            </h2>
            <p className="text-xs text-zinc-500">
              Live availability and deterministic ETA calculated from the Genie backend.
            </p>
          </div>
          <Link
            href="/discover"
            className="inline-flex items-center gap-1 text-sm font-semibold text-orange-600 hover:underline"
          >
            Discover all
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </div>

        {loading ? (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} className="h-56 rounded-2xl" />
            ))}
          </div>
        ) : error ? (
          <Card className="p-8 text-center">
            <p className="text-sm text-red-700">{error}</p>
            <Button onClick={() => void loadHome()} variant="outline" className="mt-4">
              Retry
            </Button>
          </Card>
        ) : restaurants.length === 0 ? (
          <Card className="p-8 text-center text-sm text-zinc-500">
            No restaurants found for your current city.
          </Card>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {restaurants.map((r) => (
              <RestaurantCard key={r.id} restaurant={r} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
