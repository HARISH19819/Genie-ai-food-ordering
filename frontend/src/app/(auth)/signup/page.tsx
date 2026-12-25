"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertCircle, ArrowRight, Loader2 } from "lucide-react";
import { GenieLogo } from "@/components/layout/GenieLogo";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { ApiError, authApi } from "@/lib/api/client";
import { useAuthStore } from "@/stores/authStore";
import {
  DIET_OPTIONS,
  KNOWN_ALLERGENS,
  SUPPORTED_CITIES,
  formatAllergenLabel,
} from "@/lib/utils/format";
import type { DietType } from "@/types/api";

export default function SignupPage() {
  const router = useRouter();
  const setUser = useAuthStore((s) => s.setUser);

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [city, setCity] = useState<string>("Bengaluru");
  const [addressLine, setAddressLine] = useState("");
  const [diet, setDiet] = useState<DietType>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [budget, setBudget] = useState("");
  const [loading, setLoading] = useState(false);
  const [slowWait, setSlowWait] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Silently wake Render Free while the user fills out the signup form.
  useEffect(() => {
    authApi.warmup();
  }, []);

  useEffect(() => {
    if (!loading) {
      setSlowWait(false);
      return;
    }
    const timer = window.setTimeout(() => setSlowWait(true), 4000);
    return () => window.clearTimeout(timer);
  }, [loading]);

  function toggleAllergen(item: string) {
    setAllergens((prev) =>
      prev.includes(item) ? prev.filter((x) => x !== item) : [...prev, item],
    );
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (password.length < 8 || !/[A-Za-z]/.test(password) || !/\d/.test(password)) {
      setError("Password must be at least 8 characters with both letters and numbers.");
      return;
    }

    setLoading(true);
    try {
      const parsedBudget = budget.trim() ? Number(budget) : undefined;
      const { user } = await authApi.signup({
        email: email.trim(),
        password,
        full_name: fullName.trim() || undefined,
        city,
        address_line: addressLine.trim() || undefined,
        diet,
        allergens,
        default_budget: parsedBudget && parsedBudget > 0 ? parsedBudget : undefined,
      });
      setUser(user);
      router.replace("/");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to create account.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-[#FAF9F6] px-4 py-10">
      <div className="w-full max-w-lg space-y-6">
        <div className="flex flex-col items-center text-center">
          <GenieLogo />
          <h1 className="mt-5 font-display text-2xl font-bold text-zinc-900">
            Create your Genie account
          </h1>
          <p className="mt-1.5 text-sm text-zinc-500">
            Set your dietary and allergen guardrails once — enforced everywhere.
          </p>
        </div>

        <Card className="p-6">
          {error && (
            <div
              role="alert"
              className="mb-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label htmlFor="full-name" className="block text-xs font-medium text-zinc-700">
                  Full name
                </label>
                <Input
                  id="full-name"
                  placeholder="Riya Sharma"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                />
              </div>

              <div className="space-y-1.5">
                <label htmlFor="city" className="block text-xs font-medium text-zinc-700">
                  City
                </label>
                <Select id="city" value={city} onChange={(e) => setCity(e.target.value)}>
                  {SUPPORTED_CITIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </Select>
              </div>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="email" className="block text-xs font-medium text-zinc-700">
                Email address
              </label>
              <Input
                id="email"
                type="email"
                autoComplete="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="password" className="block text-xs font-medium text-zinc-700">
                Password (8+ chars, letters & numbers)
              </label>
              <Input
                id="password"
                type="password"
                autoComplete="new-password"
                placeholder="Create a strong password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label htmlFor="diet" className="block text-xs font-medium text-zinc-700">
                  Dietary preference
                </label>
                <Select id="diet" value={diet} onChange={(e) => setDiet(e.target.value as DietType)}>
                  {DIET_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </Select>
              </div>

              <div className="space-y-1.5">
                <label htmlFor="budget" className="block text-xs font-medium text-zinc-700">
                  Default budget (INR, optional)
                </label>
                <Input
                  id="budget"
                  type="number"
                  min={1}
                  placeholder="500"
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="address" className="block text-xs font-medium text-zinc-700">
                Delivery address (optional)
              </label>
              <Input
                id="address"
                placeholder="Street, area, landmark"
                value={addressLine}
                onChange={(e) => setAddressLine(e.target.value)}
              />
            </div>

            <div className="space-y-1.5">
              <span className="block text-xs font-medium text-zinc-700">
                Allergens to strictly avoid
              </span>
              <div className="flex flex-wrap gap-1.5">
                {KNOWN_ALLERGENS.map((item) => {
                  const selected = allergens.includes(item);
                  return (
                    <button
                      key={item}
                      type="button"
                      onClick={() => toggleAllergen(item)}
                      className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors cursor-pointer ${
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

            <Button type="submit" className="w-full" size="lg" disabled={loading}>
              {loading ? (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <>
                  Create account
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </>
              )}
            </Button>
            {slowWait && (
              <p className="text-center text-xs text-amber-700" role="status">
                Waking up the free-tier server (first request after idle can take up to a minute)…
              </p>
            )}
          </form>

          <p className="mt-5 text-center text-xs text-zinc-500">
            Already have an account?{" "}
            <Link href="/login" className="font-semibold text-orange-600 hover:underline">
              Sign in
            </Link>
          </p>
        </Card>
      </div>
    </div>
  );
}
