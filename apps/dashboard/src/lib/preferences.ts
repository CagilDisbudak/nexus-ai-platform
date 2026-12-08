import { create } from "zustand";
import { persist } from "zustand/middleware";

export type Locale = "en" | "tr";

export const LOCALES: { value: Locale; label: string; tag: string }[] = [
  { value: "en", label: "EN", tag: "en-US" },
  { value: "tr", label: "TR", tag: "tr-TR" },
];

interface PreferencesState {
  /** Interface language. English is the source language; Turkish is a translation (ADR-0045). */
  locale: Locale;
  /** Ambient motion (live edges, pulses). The OS "reduce motion" setting always wins. */
  motion: boolean;
  setLocale: (locale: Locale) => void;
  setMotion: (motion: boolean) => void;
}

/** Display preferences only; nothing sensitive is persisted. */
export const usePreferencesStore = create<PreferencesState>()(
  persist(
    (set) => ({
      locale: "en",
      motion: true,
      setLocale: (locale) => set({ locale }),
      setMotion: (motion) => set({ motion }),
    }),
    { name: "nexus.preferences" },
  ),
);

export function applyPreferences({ locale, motion }: { locale: Locale; motion: boolean }): void {
  const root = document.documentElement;
  root.lang = locale;
  root.dataset.motion = motion ? "on" : "off";
}
