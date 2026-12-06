import type * as React from "react";
import { useRef } from "react";

import { cn } from "@/lib/utils";

export interface TabItem<T extends string> {
  value: T;
  label: string;
  icon?: React.ComponentType<{ className?: string }>;
  /** Short status text after the label, e.g. a count. */
  badge?: React.ReactNode;
}

/** Accessible tabs (arrow keys move between tabs); render the panel with `tabPanelProps` (tab-panel.ts). */
export function TabList<T extends string>({
  label,
  idPrefix,
  tabs,
  value,
  onChange,
  className,
}: {
  label: string;
  idPrefix: string;
  tabs: TabItem<T>[];
  value: T;
  onChange: (value: T) => void;
  className?: string;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  function onKeyDown(event: React.KeyboardEvent, index: number) {
    const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    const next = (index + step + tabs.length) % tabs.length;
    const tab = tabs[next];
    if (!tab) return;
    onChange(tab.value);
    refs.current[next]?.focus();
  }
  return (
    <div
      role="tablist"
      aria-label={label}
      className={cn("inline-flex max-w-full flex-wrap rounded-md border p-0.5", className)}
    >
      {tabs.map((item, index) => (
        <button
          key={item.value}
          ref={(element) => {
            refs.current[index] = element;
          }}
          type="button"
          role="tab"
          id={`${idPrefix}-tab-${item.value}`}
          aria-selected={value === item.value}
          aria-controls={`${idPrefix}-panel-${item.value}`}
          tabIndex={value === item.value ? 0 : -1}
          onClick={() => onChange(item.value)}
          onKeyDown={(event) => onKeyDown(event, index)}
          className={cn(
            "inline-flex items-center gap-1.5 rounded-[5px] px-3 py-1 text-sm transition-colors [&>svg]:size-4",
            value === item.value
              ? "bg-secondary font-medium text-secondary-foreground"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          {item.icon && <item.icon />} {item.label}
          {item.badge !== undefined && item.badge !== null && (
            <span className="text-xs text-muted-foreground tabular-nums">{item.badge}</span>
          )}
        </button>
      ))}
    </div>
  );
}
