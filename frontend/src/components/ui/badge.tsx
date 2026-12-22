import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils/cn";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium",
  {
    variants: {
      variant: {
        neutral: "bg-stone-100 text-zinc-700",
        brand: "bg-orange-50 text-orange-700 border border-orange-200/70",
        veg: "bg-emerald-50 text-emerald-700 border border-emerald-200/70",
        egg: "bg-amber-50 text-amber-800 border border-amber-200/70",
        nonveg: "bg-rose-50 text-rose-700 border border-rose-200/70",
        jain: "bg-violet-50 text-violet-700 border border-violet-200/70",
        warning: "bg-amber-50 text-amber-800 border border-amber-200",
        danger: "bg-red-50 text-red-700 border border-red-200",
        success: "bg-emerald-50 text-emerald-700 border border-emerald-200",
      },
    },
    defaultVariants: {
      variant: "neutral",
    },
  },
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
