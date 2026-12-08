import { useMemo } from "react";

import { tr } from "@/lib/i18n/tr";
import { LOCALES, type Locale, usePreferencesStore } from "@/lib/preferences";

/**
 * Minimal localization (ADR-0045). English source strings are the keys; a missing translation falls
 * back to English, and `i18n-coverage.test.ts` fails the build when a `t()`/`tp()` literal has no
 * Turkish entry. Placeholders use `{name}`.
 */
const DICTIONARIES: Record<Locale, Readonly<Record<string, string>> | null> = { en: null, tr };

export type Vars = Record<string, string | number>;

function interpolate(template: string, vars?: Vars): string {
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (match, key: string) =>
    key in vars ? String(vars[key]) : match,
  );
}

export function translate(locale: Locale, text: string, vars?: Vars): string {
  return interpolate(DICTIONARIES[locale]?.[text] ?? text, vars);
}

export function localeTag(locale: Locale): string {
  return LOCALES.find((item) => item.value === locale)?.tag ?? "en-US";
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 31_536_000],
  ["month", 2_592_000],
  ["week", 604_800],
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

export interface I18n {
  locale: Locale;
  /** Translate an English source string. */
  t: (text: string, vars?: Vars) => string;
  /** Translate a count-dependent string; `{count}` is filled in. */
  tp: (count: number, one: string, other: string, vars?: Vars) => string;
  number: (value: number, options?: Intl.NumberFormatOptions) => string;
  compact: (value: number) => string;
  relative: (value: string | null | undefined, now?: Date) => string;
  time: (value: Date) => string;
}

export function createI18n(locale: Locale): I18n {
  const tag = localeTag(locale);
  const numberFormat = new Intl.NumberFormat(tag);
  const compactFormat = new Intl.NumberFormat(tag, {
    notation: "compact",
    maximumFractionDigits: 1,
  });
  const relativeFormat = new Intl.RelativeTimeFormat(tag, { numeric: "auto" });
  const timeFormat = new Intl.DateTimeFormat(tag, { hour: "2-digit", minute: "2-digit" });
  const t = (text: string, vars?: Vars) => translate(locale, text, vars);
  return {
    locale,
    t,
    tp: (count, one, other, vars) =>
      t(count === 1 ? one : other, { count: numberFormat.format(count), ...vars }),
    number: (value, options) =>
      options ? new Intl.NumberFormat(tag, options).format(value) : numberFormat.format(value),
    compact: (value) => compactFormat.format(value),
    relative: (value, now = new Date()) => {
      if (!value) return t("never");
      const seconds = Math.round((new Date(value).getTime() - now.getTime()) / 1000);
      for (const [unit, size] of UNITS) {
        if (Math.abs(seconds) >= size)
          return relativeFormat.format(Math.round(seconds / size), unit);
      }
      return Math.abs(seconds) < 30 ? t("just now") : relativeFormat.format(seconds, "second");
    },
    time: (value) => timeFormat.format(value),
  };
}

export function useI18n(): I18n {
  const locale = usePreferencesStore((state) => state.locale);
  return useMemo(() => createI18n(locale), [locale]);
}
