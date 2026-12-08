import {
  BoxIcon,
  CornerDownLeftIcon,
  LanguagesIcon,
  type LucideIcon,
  MoonIcon,
  PauseIcon,
  PlayIcon,
  SearchIcon,
  SunIcon,
} from "lucide-react";
import { Dialog as DialogPrimitive } from "radix-ui";
import type * as React from "react";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";

import type { NavArea } from "@/components/layout/nav-items";
import { useOrg } from "@/features/organizations/org-context";
import { localeTag, useI18n } from "@/lib/i18n";
import { usePreferencesStore } from "@/lib/preferences";
import { useThemeStore } from "@/lib/theme";
import { useUiStore } from "@/lib/ui-store";
import { cn } from "@/lib/utils";

interface Command {
  id: string;
  group: string;
  label: string;
  hint?: string;
  icon: LucideIcon;
  /** Extra text to match, e.g. the English label when the interface is in Turkish. */
  keywords: string;
  run: () => void;
}

/** ⌘K / Ctrl+K: jump to any page you can open, switch workspace, or change a preference. */
export function CommandPalette({ areas }: { areas: NavArea[] }) {
  const open = useUiStore((state) => state.paletteOpen);
  const setOpen = useUiStore((state) => state.setPaletteOpen);
  const navigate = useNavigate();
  const { t, locale } = useI18n();
  const { workspaces, currentWorkspace, workspacePath } = useOrg();
  const { theme, toggle: toggleTheme } = useThemeStore();
  const { setLocale, motion, setMotion } = usePreferencesStore();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const listId = useId();
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen(!useUiStore.getState().paletteOpen);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [setOpen]);

  const commands = useMemo<Command[]>(() => {
    const goTo = t("Go to");
    const list: Command[] = areas.flatMap((area) =>
      area.items.map((item) => ({
        id: `go:${item.to}`,
        group: goTo,
        label: t(item.label),
        hint: t(area.title),
        icon: item.icon,
        keywords: `${item.label} ${area.title}`,
        run: () => void navigate(item.to),
      })),
    );
    for (const workspace of workspaces)
      if (workspace.id !== currentWorkspace?.id)
        list.push({
          id: `ws:${workspace.id}`,
          group: t("Workspaces"),
          label: t("Switch to {name}", { name: workspace.name }),
          icon: BoxIcon,
          keywords: `workspace ${workspace.slug}`,
          run: () => void navigate(workspacePath(workspace)),
        });
    const preferences = t("Preferences");
    list.push(
      {
        id: "pref:theme",
        group: preferences,
        label: theme === "dark" ? t("Switch to light mode") : t("Switch to dark mode"),
        icon: theme === "dark" ? SunIcon : MoonIcon,
        keywords: "theme dark light tema",
        run: toggleTheme,
      },
      {
        id: "pref:locale",
        group: preferences,
        label: locale === "en" ? "Türkçe'ye geç" : "Switch to English",
        icon: LanguagesIcon,
        keywords: "language dil turkish english türkçe",
        run: () => setLocale(locale === "en" ? "tr" : "en"),
      },
      {
        id: "pref:motion",
        group: preferences,
        label: motion ? t("Pause live motion") : t("Resume live motion"),
        icon: motion ? PauseIcon : PlayIcon,
        keywords: "motion animation",
        run: () => setMotion(!motion),
      },
    );
    return list;
  }, [
    areas,
    workspaces,
    currentWorkspace,
    workspacePath,
    navigate,
    t,
    theme,
    toggleTheme,
    locale,
    setLocale,
    motion,
    setMotion,
  ]);

  const tag = localeTag(locale);
  const needle = query.trim().toLocaleLowerCase(tag);
  const results = needle
    ? commands.filter((command) =>
        `${command.label} ${command.hint ?? ""} ${command.keywords}`
          .toLocaleLowerCase(tag)
          .includes(needle),
      )
    : commands;
  const selected = Math.min(active, Math.max(results.length - 1, 0));

  useEffect(() => {
    listRef.current
      ?.querySelector(`[data-index="${selected}"]`)
      ?.scrollIntoView({ block: "nearest" });
  }, [selected]);

  function close() {
    setOpen(false);
    setQuery("");
    setActive(0);
  }

  function run(command: Command | undefined) {
    if (!command) return;
    close();
    command.run();
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((selected + 1) % Math.max(results.length, 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((selected - 1 + results.length) % Math.max(results.length, 1));
    } else if (event.key === "Enter") {
      event.preventDefault();
      run(results[selected]);
    }
  }

  return (
    <DialogPrimitive.Root open={open} onOpenChange={(next) => (next ? setOpen(true) : close())}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-[#04060a]/50 backdrop-blur-[3px] data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:animate-in data-[state=open]:fade-in-0" />
        <DialogPrimitive.Content
          aria-describedby={undefined}
          className="fixed top-[14vh] left-1/2 z-50 w-[calc(100%-2rem)] max-w-[600px] -translate-x-1/2 overflow-hidden rounded-2xl border bg-popover text-popover-foreground shadow-pop data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95 data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:slide-in-from-top-2 data-[state=open]:zoom-in-[0.97]"
        >
          <DialogPrimitive.Title className="sr-only">{t("Command palette")}</DialogPrimitive.Title>
          <div className="flex items-center gap-3 border-b px-4">
            <SearchIcon className="size-4 shrink-0 text-muted-foreground" />
            <input
              autoFocus
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setActive(0);
              }}
              onKeyDown={onKeyDown}
              placeholder={t("Search pages, workspaces, and preferences…")}
              role="combobox"
              aria-expanded="true"
              aria-controls={listId}
              aria-activedescendant={results[selected] ? `${listId}-${selected}` : undefined}
              aria-label={t("Search")}
              className="h-14 flex-1 bg-transparent text-[15px] outline-none placeholder:text-muted-foreground"
            />
            <kbd className="rounded border bg-muted px-1.5 font-mono text-[10.5px] leading-[18px] text-muted-foreground">
              Esc
            </kbd>
          </div>
          <div
            ref={listRef}
            id={listId}
            role="listbox"
            aria-label={t("Results")}
            className="max-h-[min(420px,60vh)] overflow-y-auto p-2"
          >
            {results.length === 0 && (
              <p className="px-3 py-10 text-center text-sm text-muted-foreground">
                {t("No results for “{query}”", { query: query.trim() })}
              </p>
            )}
            {results.map((command, index) => {
              const header = index === 0 || results[index - 1]?.group !== command.group;
              return (
                <div key={command.id} role="presentation">
                  {header && (
                    <p
                      role="presentation"
                      className="px-3 pt-3 pb-1.5 font-mono text-[10.5px] tracking-[0.12em] text-muted-foreground uppercase first:pt-1"
                    >
                      {command.group}
                    </p>
                  )}
                  <div
                    id={`${listId}-${index}`}
                    role="option"
                    aria-selected={index === selected}
                    data-index={index}
                    onMouseMove={() => setActive(index)}
                    onClick={() => run(command)}
                    className={cn(
                      "flex cursor-pointer items-center gap-3 rounded-lg px-3 py-2 text-[13.5px]",
                      index === selected && "bg-accent",
                    )}
                  >
                    <command.icon className="size-4 shrink-0 text-muted-foreground" />
                    <span className="min-w-0 flex-1 truncate">{command.label}</span>
                    {command.hint && (
                      <span className="text-xs text-muted-foreground">{command.hint}</span>
                    )}
                    {index === selected && (
                      <CornerDownLeftIcon className="size-3.5 text-muted-foreground" />
                    )}
                  </div>
                </div>
              );
            })}
          </div>
          <div className="flex items-center gap-4 border-t bg-surface-2 px-4 py-2 font-mono text-[10.5px] text-muted-foreground">
            <span>↑↓ {t("navigate")}</span>
            <span>↵ {t("open")}</span>
            <span>esc {t("close")}</span>
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
