"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertCircle, ArrowRight, Loader2, Sparkles } from "lucide-react";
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

export default function LoginPage() {
  const router = useRouter();
  const setUser = useAuthStore((s) => s.setUser);

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Evaluation / demo session panel
  const [showEval, setShowEval] = useState(false);
  const [evalDiet, setEvalDiet] = useState<DietType>("veg");
  const [evalCity, setEvalCity] = useState<string>("Bengaluru");
  const [evalAllergens, setEvalAllergens] = useState<string[]>([]);
  const [evalBudget, setEvalBudget] = useState("500");
  const [evalLoading, setEvalLoading] = useState(false);
  const [slowWait, setSlowWait] = useState(false);

  // Silently wake Render Free while the user enters credentials.
  useEffect(() => {
    authApi.warmup();
  }, []);

  useEffect(() => {
    if (!loading && !evalLoading) {
      setSlowWait(false);
      return;
    }
    const timer = window.setTimeout(() => setSlowWait(true), 4000);
    return () => window.clearTimeout(timer);
  }, [loading, evalLoading]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!email.trim() || !password) {
      setError("Please enter both your email and password.");
      return;
    }
    setLoading(true);
    try {
      const { user } = await authApi.login(email.trim(), password);
      setUser(user);
      router.replace("/");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to sign in.");
    } finally {
      setLoading(false);
    }
  }

  async function handleEvalEntry(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setEvalLoading(true);
    try {
      const parsedBudget = evalBudget.trim() ? Number(evalBudget) : undefined;
      const { user } = await authApi.evalToken({
        diet: evalDiet,
        allergens: evalAllergens,
        city: evalCity,
        budget: parsedBudget && parsedBudget > 0 ? parsedBudget : undefined,
      });
      setUser(user);
      router.replace("/");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to start demo session.");
    } finally {
      setEvalLoading(false);
    }
  }

  function toggleAllergen(item: string) {
    setEvalAllergens((prev) =>
      prev.includes(item) ? prev.filter((x) => x !== item) : [...prev, item],
    );
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-[#FAF9F6] px-4 py-10">
      <div className="w-full max-w-md space-y-6">
        <div className="flex flex-col items-center text-center">
          <GenieLogo />
          <h1 className="mt-5 font-display text-2xl font-bold text-zinc-900">
            Welcome back
          </h1>
          <p className="mt-1.5 text-sm text-zinc-500">
            Sign in to discover safe meals and order with Genie.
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

          <form onSubmit={handleLogin} className="space-y-4">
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
                Password
              </label>
              <Input
                id="password"
                type="password"
                autoComplete="current-password"
                placeholder="Enter your password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>

            <Button type="submit" className="w-full" size="lg" disabled={loading}>
              {loading ? (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <>
                  Sign in
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </>
              )}
            </Button>
            {slowWait && (
              <p className="text-center text-xs text-amber-700" role="status">
                Waking up the free-tier server (first sign-in after idle can take up to a minute)…
              </p>
            )}
          </form>

          <p className="mt-5 text-center text-xs text-zinc-500">
            New to Genie?{" "}
            <Link href="/signup" className="font-semibold text-orange-600 hover:underline">
              Create an account
            </Link>
          </p>
        </Card>

        {/* Evaluation / Hackathon Demo Entry */}
        <Card className="p-5">
          <button
            type="button"
            onClick={() => setShowEval((v) => !v)}
            className="flex w-full items-center justify-between text-left cursor-pointer"
          >
            <span className="inline-flex items-center gap-2 text-sm font-semibold text-zinc-800">
              <Sparkles className="h-4 w-4 text-orange-600" aria-hidden="true" />
              Try an isolated evaluation session
            </span>
            <span className="text-xs font-medium text-orange-600">
              {showEval ? "Hide" : "Configure"}
            </span>
          </button>

          {showEval && (
            <form onSubmit={handleEvalEntry} className="mt-4 space-y-3 border-t border-stone-100 pt-4">
              <p className="text-xs text-zinc-500">
                Uses <code className="rounded bg-stone-100 px-1 py-0.5">POST /api/eval/token</code>{" "}
                to create an ephemeral sandbox profile with deterministic city-centroid ETA fallback.
              </p>

              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1">
                  <label htmlFor="eval-diet" className="block text-xs font-medium text-zinc-700">
                    Diet
                  </label>
                  <Select
                    id="eval-diet"
                    value={evalDiet}
                    onChange={(e) => setEvalDiet(e.target.value as DietType)}
                  >
                    {DIET_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </Select>
                </div>

                <div className="space-y-1">
                  <label htmlFor="eval-city" className="block text-xs font-medium text-zinc-700">
                    City
                  </label>
                  <Select
                    id="eval-city"
                    value={evalCity}
                    onChange={(e) => setEvalCity(e.target.value)}
                  >
                    {SUPPORTED_CITIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </Select>
                </div>
              </div>

              <div className="space-y-1">
                <label htmlFor="eval-budget" className="block text-xs font-medium text-zinc-700">
                  Budget (INR, optional)
                </label>
                <Input
                  id="eval-budget"
                  type="number"
                  min={1}
                  placeholder="500"
                  value={evalBudget}
                  onChange={(e) => setEvalBudget(e.target.value)}
                />
              </div>

              <div className="space-y-1.5">
                <span className="block text-xs font-medium text-zinc-700">Allergens to avoid</span>
                <div className="flex flex-wrap gap-1.5">
                  {KNOWN_ALLERGENS.map((item) => {
                    const selected = evalAllergens.includes(item);
                    return (
                      <button
                        key={item}
                        type="button"
                        onClick={() => toggleAllergen(item)}
                        className={`rounded-full border px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer ${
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

              <Button type="submit" variant="secondary" className="w-full" disabled={evalLoading}>
                {evalLoading ? (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  "Start Evaluation Session"
                )}
              </Button>
            </form>
          )}
        </Card>
      </div>
    </div>
  );
}
