import Link from "next/link";
import { Clock, MapPin, Star, UtensilsCrossed } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { formatINR, formatPriceBand, getOpensAtLabel } from "@/lib/utils/format";
import type { RestaurantSummary } from "@/types/api";

const CUISINE_ACCENTS: Record<string, string> = {
  "South Indian": "from-amber-50 to-orange-50 text-amber-800 border-amber-100",
  "North Indian": "from-orange-50 to-rose-50 text-orange-800 border-orange-100",
  Biryani: "from-rose-50 to-amber-50 text-rose-800 border-rose-100",
  Chinese: "from-red-50 to-orange-50 text-red-800 border-red-100",
  Desserts: "from-pink-50 to-violet-50 text-pink-800 border-pink-100",
  Healthy: "from-emerald-50 to-teal-50 text-emerald-800 border-emerald-100",
  Seafood: "from-sky-50 to-cyan-50 text-sky-800 border-sky-100",
  "Street Food": "from-yellow-50 to-orange-50 text-yellow-800 border-yellow-100",
};

export function RestaurantCard({ restaurant }: { restaurant: RestaurantSummary }) {
  const accent =
    CUISINE_ACCENTS[restaurant.cuisine] ??
    "from-stone-50 to-orange-50/40 text-zinc-700 border-stone-200/70";

  return (
    <Link
      href={`/discover/${encodeURIComponent(restaurant.id)}`}
      className="group block focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-orange-500/40 rounded-2xl"
    >
      <Card className="h-full overflow-hidden transition-all duration-200 hover:-translate-y-0.5 hover:border-orange-200 hover:shadow-md">
        <div
          className={`flex h-24 items-end justify-between border-b bg-gradient-to-br p-4 ${accent}`}
        >
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide">
            <UtensilsCrossed className="h-4 w-4 opacity-75" aria-hidden="true" />
            <span>{restaurant.cuisine}</span>
          </div>
          {restaurant.is_available ? (
            <Badge variant="success">Open</Badge>
          ) : (
            <Badge variant="danger">
              {restaurant.is_open ? "Closed now" : "Unavailable"}
            </Badge>
          )}
        </div>

        <div className="space-y-3 p-4">
          <div className="flex items-start justify-between gap-2">
            <div>
              <h3 className="font-display text-base font-bold text-zinc-900 group-hover:text-orange-700 transition-colors">
                {restaurant.name}
              </h3>
              <p className="mt-0.5 inline-flex items-center gap-1 text-xs text-zinc-500">
                <MapPin className="h-3 w-3" aria-hidden="true" />
                {restaurant.city} · {formatPriceBand(restaurant.price_band)}
              </p>
            </div>
            <span className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-emerald-600 px-2 py-1 text-xs font-semibold text-white">
              <Star className="h-3 w-3 fill-current" aria-hidden="true" />
              {Number(restaurant.rating).toFixed(1)}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {restaurant.veg_available && <Badge variant="veg">Veg options</Badge>}
            {restaurant.jain_available && <Badge variant="jain">Jain</Badge>}
            <Badge variant="neutral">{restaurant.dish_count} dishes</Badge>
            {restaurant.min_dish_price != null && (
              <Badge variant="brand">
                {restaurant.max_dish_price != null &&
                Number(restaurant.max_dish_price) !== Number(restaurant.min_dish_price)
                  ? `${formatINR(restaurant.min_dish_price)}–${formatINR(restaurant.max_dish_price)}`
                  : formatINR(restaurant.min_dish_price)}
              </Badge>
            )}
          </div>

          <div className="flex items-center justify-between border-t border-stone-100 pt-2.5 text-xs text-zinc-500">
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3.5 w-3.5" aria-hidden="true" />
              {restaurant.deliverable_to_user === false
                ? "Out of delivery area"
                : !restaurant.is_available
                  ? getOpensAtLabel(restaurant.open_hours, restaurant.is_open)
                  : restaurant.eta_minutes
                    ? `${restaurant.eta_minutes} min est.`
                    : restaurant.open_hours}
            </span>
            <span>{restaurant.open_hours}</span>
          </div>
        </div>
      </Card>
    </Link>
  );
}
