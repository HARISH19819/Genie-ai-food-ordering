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
        <svg
          viewBox="0 0 24 24"
          className="h-5 w-5"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <circle cx="12" cy="6.2" r="1.2" fill="currentColor" stroke="none" />
          <path d="M5 15.5a7 7 0 0 1 14 0" />
          <path d="M3 17.5h18" />
          <path d="M7.5 20h9" strokeOpacity="0.8" />
        </svg>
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
