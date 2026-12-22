import { Sparkles } from "lucide-react";
import { cn } from "@/lib/utils/cn";

export function GenieLogo({
  compact = false,
  className,
}: {
  compact?: boolean;
  className?: string;
}) {
  return (
    <span className={cn("inline-flex items-center gap-2.5 select-none", className)}>
      <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-orange-600 text-white shadow-sm">
        <Sparkles className="h-5 w-5" aria-hidden="true" />
      </span>
      {!compact && (
        <span className="flex flex-col leading-none">
          <span className="font-display text-lg font-extrabold tracking-tight text-zinc-900">
            Genie
          </span>
          <span className="text-[10px] font-medium uppercase tracking-wider text-zinc-500">
            by Twiggy
          </span>
        </span>
      )}
    </span>
  );
}
