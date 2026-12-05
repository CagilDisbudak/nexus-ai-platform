import { Badge } from "@/components/ui/badge";

export function CapabilityBadges({
  streaming,
  tools,
  structured,
  vision,
}: {
  streaming: boolean;
  tools: boolean;
  structured: boolean;
  vision: boolean;
}) {
  const items = [
    streaming && "Streaming",
    tools && "Tools",
    structured && "JSON schema",
    vision && "Vision",
  ].filter((item): item is string => Boolean(item));
  if (items.length === 0) return <span className="text-xs text-muted-foreground">Text only</span>;
  return (
    <div className="flex max-w-56 flex-wrap gap-1">
      {items.map((item) => (
        <Badge key={item} variant="outline">
          {item}
        </Badge>
      ))}
    </div>
  );
}
