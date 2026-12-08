import { QueryClientProvider } from "@tanstack/react-query";
import { useEffect } from "react";
import type * as React from "react";

import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { queryClient } from "@/lib/query-client";
import { applyPreferences, usePreferencesStore } from "@/lib/preferences";
import { applyTheme, useThemeStore } from "@/lib/theme";

function ThemeSync() {
  const theme = useThemeStore((state) => state.theme);
  useEffect(() => applyTheme(theme), [theme]);
  return null;
}

function PreferencesSync() {
  const locale = usePreferencesStore((state) => state.locale);
  const motion = usePreferencesStore((state) => state.motion);
  useEffect(() => applyPreferences({ locale, motion }), [locale, motion]);
  return null;
}

export function AppProviders({ children }: { children: React.ReactNode }) {
  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider delayDuration={300}>
        <ThemeSync />
        <PreferencesSync />
        {children}
        <Toaster />
      </TooltipProvider>
    </QueryClientProvider>
  );
}
