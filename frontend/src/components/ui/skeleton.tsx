import { cn } from "@/lib/utils/cn";

export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      className={cn("animate-pulse rounded-xl bg-stone-200/70", className)}
      aria-hidden="true"
    />
  );
}
