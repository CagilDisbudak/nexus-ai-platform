import { ChevronDownIcon, ChevronRightIcon, FileIcon, FolderIcon, SearchIcon } from "lucide-react";
import { useMemo, useState } from "react";
import type * as React from "react";

import { ancestors, buildTree, type TreeNode } from "@/components/code/tree";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

interface FileTreeProps {
  paths: string[];
  selected: string | null;
  onSelect: (path: string) => void;
  /** Accessible name of the tree, e.g. "Repository files". */
  label: string;
  /** Optional marker next to a file (for example the change kind in a sandbox). */
  decorate?: (path: string) => React.ReactNode;
  className?: string;
}

function Row({
  node,
  depth,
  open,
  toggle,
  selected,
  onSelect,
  decorate,
}: {
  node: TreeNode;
  depth: number;
  open: ReadonlySet<string>;
  toggle: (path: string) => void;
  selected: string | null;
  onSelect: (path: string) => void;
  decorate?: (path: string) => React.ReactNode;
}) {
  const expanded = open.has(node.path);
  const indent = { paddingLeft: `${depth * 12 + 6}px` };
  if (node.type === "directory")
    return (
      <li>
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => toggle(node.path)}
          className="flex w-full items-center gap-1 rounded px-1 py-0.5 text-left text-sm hover:bg-muted"
          style={indent}
        >
          {expanded ? (
            <ChevronDownIcon className="size-3.5 shrink-0 text-muted-foreground" />
          ) : (
            <ChevronRightIcon className="size-3.5 shrink-0 text-muted-foreground" />
          )}
          <FolderIcon className="size-3.5 shrink-0 text-muted-foreground" />
          <span className="truncate">{node.name}</span>
        </button>
        {expanded && (
          <ul>
            {node.children.map((child) => (
              <Row
                key={child.path}
                node={child}
                depth={depth + 1}
                open={open}
                toggle={toggle}
                selected={selected}
                onSelect={onSelect}
                decorate={decorate}
              />
            ))}
          </ul>
        )}
      </li>
    );
  return (
    <li>
      <button
        type="button"
        aria-current={selected === node.path ? "true" : undefined}
        title={node.path}
        onClick={() => onSelect(node.path)}
        className={cn(
          "flex w-full items-center gap-1 rounded px-1 py-0.5 text-left text-sm hover:bg-muted",
          selected === node.path && "bg-secondary font-medium text-secondary-foreground",
        )}
        style={{ paddingLeft: `${depth * 12 + 20}px` }}
      >
        <FileIcon className="size-3.5 shrink-0 text-muted-foreground" />
        <span className="truncate">{node.name}</span>
        {decorate?.(node.path)}
      </button>
    </li>
  );
}

/** A collapsible file tree with a path filter. */
export function FileTree({ paths, selected, onSelect, label, decorate, className }: FileTreeProps) {
  const tree = useMemo(() => buildTree(paths), [paths]);
  const [filter, setFilter] = useState("");
  const [open, setOpen] = useState<Set<string>>(() => {
    // Top-level directories start expanded, plus the way down to the selected file.
    const initial = new Set(tree.filter((node) => node.type === "directory").map((n) => n.path));
    for (const directory of selected ? ancestors(selected) : []) initial.add(directory);
    return initial;
  });
  const [lastSelected, setLastSelected] = useState(selected);
  if (selected !== lastSelected) {
    // A file opened from elsewhere (search, graph, impact): expand the way down to it.
    setLastSelected(selected);
    const missing = selected ? ancestors(selected).filter((path) => !open.has(path)) : [];
    if (missing.length) setOpen(new Set([...open, ...missing]));
  }
  const toggle = (path: string) =>
    setOpen((current) => {
      const next = new Set(current);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  const needle = filter.trim().toLowerCase();
  const matches = needle ? paths.filter((path) => path.toLowerCase().includes(needle)) : [];

  return (
    <nav aria-label={label} className={cn("flex min-h-0 flex-col gap-2", className)}>
      <div className="relative">
        <SearchIcon className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground" />
        <Input
          aria-label="Filter files"
          placeholder="Filter files"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
          className="h-8 pl-7 text-sm"
        />
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
        {needle ? (
          matches.length === 0 ? (
            <p className="px-1 text-xs text-muted-foreground">No file matches “{filter}”.</p>
          ) : (
            <ul>
              {matches.slice(0, 300).map((path) => (
                <li key={path}>
                  <button
                    type="button"
                    aria-current={selected === path ? "true" : undefined}
                    onClick={() => onSelect(path)}
                    className={cn(
                      "flex w-full items-center gap-1 rounded px-1 py-0.5 text-left font-mono text-xs hover:bg-muted",
                      selected === path && "bg-secondary text-secondary-foreground",
                    )}
                  >
                    <span className="truncate">{path}</span>
                    {decorate?.(path)}
                  </button>
                </li>
              ))}
            </ul>
          )
        ) : (
          <ul>
            {tree.map((node) => (
              <Row
                key={node.path}
                node={node}
                depth={0}
                open={open}
                toggle={toggle}
                selected={selected}
                onSelect={onSelect}
                decorate={decorate}
              />
            ))}
          </ul>
        )}
      </div>
    </nav>
  );
}
