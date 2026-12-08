import { useNow, useSystemHealth } from "@/components/layout/shell-data";
import { useI18n } from "@/lib/i18n";
import { usePreferencesStore } from "@/lib/preferences";
import { cn } from "@/lib/utils";

function utcOffset(date: Date): string {
  const minutes = -date.getTimezoneOffset();
  const sign = minutes >= 0 ? "+" : "−";
  const hours = String(Math.floor(Math.abs(minutes) / 60)).padStart(2, "0");
  const rest = String(Math.abs(minutes) % 60).padStart(2, "0");
  return `UTC${sign}${hours}:${rest}`;
}

/** Bottom status line: motion switch and live figures straight from the health endpoint. */
export function StatusBar() {
  const { t, relative, time } = useI18n();
  const health = useSystemHealth();
  const motion = usePreferencesStore((state) => state.motion);
  const setMotion = usePreferencesStore((state) => state.setMotion);
  const now = useNow(1000);

  return (
    <footer className="hidden h-8 shrink-0 items-center gap-5 border-t bg-surface px-4 font-mono text-[11px] text-muted-foreground md:flex">
      <button
        type="button"
        role="switch"
        aria-checked={motion}
        aria-label={t("Live motion")}
        onClick={() => setMotion(!motion)}
        className="inline-flex items-center gap-1.5 rounded px-1 transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      >
        <span
          className={cn(
            "size-1.5 rounded-full",
            motion ? "bg-signal-dot shadow-[0_0_8px_var(--signal-dot)]" : "bg-muted-foreground",
          )}
        />
        {motion ? t("Live") : t("Paused")}
      </button>
      {health.data ? (
        <>
          <span>nexus v{health.data.version}</span>
          {Object.entries(health.data.components).map(([name, component]) => (
            <span key={name} className="inline-flex items-center gap-1.5">
              <span
                className={cn(
                  "size-1.5 rounded-full",
                  component.status === "up"
                    ? "bg-signal-dot"
                    : component.status === "degraded"
                      ? "bg-amber-dot"
                      : "bg-red-dot",
                )}
              />
              {name}
              {component.latency_ms !== undefined && (
                <span className="text-foreground/80">{component.latency_ms} ms</span>
              )}
            </span>
          ))}
          <span className="hidden lg:inline">
            {t("Checked {time}", { time: relative(health.data.checked_at, now) })}
          </span>
        </>
      ) : health.isError ? (
        <span className="text-red">{t("Control plane unreachable")}</span>
      ) : null}
      <span className="ml-auto tabular-nums">
        {time(now)} · {utcOffset(now)}
      </span>
    </footer>
  );
}
