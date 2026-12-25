"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Loader2, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, profileApi } from "@/lib/api/client";
import { useAuthStore } from "@/stores/authStore";
import { emitSync, useAutoSync } from "@/lib/utils/liveSync";
import {
  DIET_OPTIONS,
  KNOWN_ALLERGENS,
  SUPPORTED_CITIES,
  formatAllergenLabel,
} from "@/lib/utils/format";
import type { DietType, UserProfile } from "@/types/api";

export default function ProfilePage() {
  const user = useAuthStore((s) => s.user);

  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedNotice, setSavedNotice] = useState(false);

  const [diet, setDiet] = useState<DietType>("veg");
  const [city, setCity] = useState<string>("Bengaluru");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [budget, setBudget] = useState("");
  const [addressLine, setAddressLine] = useState("");

  const loadProfile = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const p = await profileApi.get();
      setProfile(p);
      setDiet(p.diet);
      setCity(p.city);
      setAllergens(p.allergens || []);
      setBudget(p.default_budget != null ? String(p.default_budget) : "");
      setAddressLine(p.address_line || "");
    } catch (err) {
      if (!silent) {
        setError(err instanceof Error ? err.message : "Failed to load profile.");
      }
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadProfile();
  }, [loadProfile]);

  // Sync only when another tab saves profile changes (avoid overwriting unsaved form edits on focus).
  useAutoSync(
    ["profile"],
    () => {
      void loadProfile(true);
    },
    { revalidateOnFocus: false },
  );

  function toggleAllergen(item: string) {
    setSavedNotice(false);
    setAllergens((prev) =>
      prev.includes(item) ? prev.filter((x) => x !== item) : [...prev, item],
    );
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSavedNotice(false);
    setSaving(true);
    try {
      const parsedBudget = budget.trim() ? Number(budget) : undefined;
      const updated = await profileApi.update({
        diet,
        city,
        allergens,
        default_budget: parsedBudget && parsedBudget > 0 ? parsedBudget : undefined,
        address_line: addressLine.trim() || undefined,
      });
      setProfile(updated);
      emitSync("profile", { notifySelf: false });
      setSavedNotice(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save preferences.");
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return (
      <div className="mx-auto max-w-2xl space-y-4">
        <Skeleton className="h-10 w-48" />
        <Skeleton className="h-80 rounded-2xl" />
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <h1 className="font-display text-2xl font-bold text-zinc-900 sm:text-3xl">
          Profile & safety preferences
        </h1>
        <p className="mt-1 text-sm text-zinc-500">
          Changing your diet or allergens immediately affects dish eligibility during add-to-cart
          and checkout revalidation.
        </p>
      </div>

      <Card className="p-6 space-y-5">
        {user && (
          <div className="flex items-center justify-between rounded-xl border border-stone-200 bg-stone-50 p-3.5 text-sm">
            <div>
              <p className="font-semibold text-zinc-900">
                {user.full_name || (user.is_eval_user ? "Evaluation Session" : "Account")}
              </p>
              <p className="text-xs text-zinc-500">
                {user.email || "Ephemeral evaluation user (no address required)"}
              </p>
            </div>
            <ShieldCheck className="h-5 w-5 text-emerald-600" aria-hidden="true" />
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        {savedNotice && (
          <div
            role="status"
            className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-medium text-emerald-800"
          >
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>Preferences saved and confirmed by the backend.</span>
          </div>
        )}

        {profile && (
          <form onSubmit={handleSave} className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label htmlFor="profile-diet" className="block text-xs font-medium text-zinc-700">
                  Dietary preference
                </label>
                <Select
                  id="profile-diet"
                  value={diet}
                  onChange={(e) => {
                    setDiet(e.target.value as DietType);
                    setSavedNotice(false);
                  }}
                >
                  {DIET_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1.5">
                <label htmlFor="profile-city" className="block text-xs font-medium text-zinc-700">
                  City
                </label>
                <Select
                  id="profile-city"
                  value={city}
                  onChange={(e) => {
                    setCity(e.target.value);
                    setSavedNotice(false);
                  }}
                >
                  {SUPPORTED_CITIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </Select>
              </div>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="profile-budget" className="block text-xs font-medium text-zinc-700">
                Default budget (INR)
              </label>
              <Input
                id="profile-budget"
                type="number"
                min={1}
                placeholder="500"
                value={budget}
                onChange={(e) => {
                  setBudget(e.target.value);
                  setSavedNotice(false);
                }}
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="profile-address" className="block text-xs font-medium text-zinc-700">
                Delivery address
              </label>
              <Input
                id="profile-address"
                placeholder="Street, area, landmark (optional for eval users)"
                value={addressLine}
                onChange={(e) => {
                  setAddressLine(e.target.value);
                  setSavedNotice(false);
                }}
              />
            </div>

            <div className="space-y-1.5">
              <span className="block text-xs font-medium text-zinc-700">
                Allergens to strictly avoid
              </span>
              <div className="flex flex-wrap gap-2">
                {KNOWN_ALLERGENS.map((item) => {
                  const selected = allergens.includes(item);
                  return (
                    <button
                      key={item}
                      type="button"
                      onClick={() => toggleAllergen(item)}
                      className={`rounded-full border px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer ${
                        selected
                          ? "border-orange-600 bg-orange-600 text-white"
                          : "border-stone-200 bg-white text-zinc-600 hover:bg-stone-50"
                      }`}
                    >
                      {formatAllergenLabel(item)}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="flex justify-end pt-2">
              <Button type="submit" size="lg" disabled={saving}>
                {saving ? (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  "Save preferences"
                )}
              </Button>
            </div>
          </form>
        )}
      </Card>
    </div>
  );
}
