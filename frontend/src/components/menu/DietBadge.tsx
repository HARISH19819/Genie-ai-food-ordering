import { Badge } from "@/components/ui/badge";
import type { VegType } from "@/types/api";

export function VegTypeBadge({
  vegType,
  jainFriendly,
}: {
  vegType: VegType;
  jainFriendly?: boolean;
}) {
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      {vegType === "veg" && (
        <Badge variant="veg">
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-600" aria-hidden="true" />
          Veg
        </Badge>
      )}
      {vegType === "egg" && (
        <Badge variant="egg">
          <span className="h-1.5 w-1.5 rounded-full bg-amber-600" aria-hidden="true" />
          Egg
        </Badge>
      )}
      {vegType === "nonveg" && (
        <Badge variant="nonveg">
          <span className="h-1.5 w-1.5 rounded-full bg-rose-600" aria-hidden="true" />
          Non-Veg
        </Badge>
      )}
      {jainFriendly && <Badge variant="jain">Jain-friendly</Badge>}
    </span>
  );
}
