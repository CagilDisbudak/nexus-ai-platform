import { Button } from "@/components/ui/button";

/** "1–25 of 80" with Previous/Next buttons; renders nothing when everything fits on one page. */
export function Pager({
  offset,
  pageSize,
  count,
  busy,
  onOffsetChange,
}: {
  offset: number;
  pageSize: number;
  count: number;
  busy?: boolean;
  onOffsetChange: (offset: number) => void;
}) {
  if (count <= pageSize) return null;
  return (
    <div className="flex items-center justify-between gap-2 border-t px-5 py-3 text-xs text-muted-foreground">
      <span>
        {offset + 1}–{Math.min(offset + pageSize, count)} of {count.toLocaleString("en")}
      </span>
      <div className="flex gap-2">
        <Button
          variant="outline"
          size="sm"
          disabled={offset === 0 || busy}
          onClick={() => onOffsetChange(Math.max(0, offset - pageSize))}
        >
          Previous
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={offset + pageSize >= count || busy}
          onClick={() => onOffsetChange(offset + pageSize)}
        >
          Next
        </Button>
      </div>
    </div>
  );
}
