"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, Users } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { groupApi } from "@/lib/api/client";
import { extractGroupCode, formatINR } from "@/lib/utils/format";
import type { GroupOrderResponse } from "@/types/api";

export default function GroupOrdersIndexPage() {
  const router = useRouter();
  const [groups, setGroups] = useState<GroupOrderResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [joinCode, setJoinCode] = useState("");
  const [joinError, setJoinError] = useState<string | null>(null);

  useEffect(() => {
    groupApi
      .list()
      .then(setGroups)
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  function handleJoin(e: React.FormEvent) {
    e.preventDefault();
    const code = extractGroupCode(joinCode);
    if (!code) {
      setJoinError("Enter a valid group code (e.g. GRP-5URMYN) or paste the full group link.");
      return;
    }
    setJoinError(null);
    router.push(`/group/${encodeURIComponent(code)}`);
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-display text-2xl font-bold text-zinc-900 sm:text-3xl">
            Group orders
          </h1>
          <p className="mt-1 text-sm text-zinc-500">
            Share a link so friends can add dishes checked against their own diet &amp; allergens.
          </p>
        </div>
        <Link href="/discover">
          <Button variant="outline" size="sm">
            Pick a restaurant
          </Button>
        </Link>
      </div>

      <Card className="p-5 space-y-2.5">
        <form onSubmit={handleJoin} className="flex flex-col gap-2 sm:flex-row">
          <Input
            placeholder="Paste share link or code (e.g. GRP-A1B2C3)"
            value={joinCode}
            onChange={(e) => {
              setJoinCode(e.target.value);
              if (joinError) setJoinError(null);
            }}
            aria-label="Group share link or code"
          />
          <Button type="submit" disabled={!joinCode.trim()}>
            Join group
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Button>
        </form>
        {joinError && (
          <p role="alert" className="text-xs font-medium text-red-700">
            {joinError}
          </p>
        )}
      </Card>

      {loading ? (
        <div className="space-y-3">
          <Skeleton className="h-20 rounded-2xl" />
          <Skeleton className="h-20 rounded-2xl" />
        </div>
      ) : groups.length === 0 ? (
        <Card className="p-10 text-center space-y-2">
          <Users className="mx-auto h-8 w-8 text-zinc-300" aria-hidden="true" />
          <p className="text-sm font-medium text-zinc-700">No group orders yet.</p>
          <p className="text-xs text-zinc-500">
            Open any restaurant in your city and click <strong>Start Group Order</strong>.
          </p>
        </Card>
      ) : (
        <div className="space-y-3">
          {groups.map((g) => (
            <Link key={g.id} href={`/group/${encodeURIComponent(g.share_code)}`} className="block">
              <Card className="flex items-center justify-between gap-4 p-4 hover:border-orange-200 transition-colors">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-display text-sm font-bold text-zinc-900">{g.title}</h2>
                    <Badge variant={g.status === "OPEN" ? "success" : "neutral"}>{g.status}</Badge>
                    {g.is_host && <Badge variant="brand">Host</Badge>}
                  </div>
                  <p className="text-xs text-zinc-500 mt-0.5">
                    {g.restaurant_name} · {g.share_code} · {g.item_count} item(s)
                  </p>
                </div>
                <span className="font-display text-sm font-bold text-zinc-900">
                  {formatINR(g.total_amount)}
                </span>
              </Card>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
