# ADR-0045: Dashboard shell, design system, and localization

- Status: Accepted
- Date: 2026-12-08

## Context

The dashboard grew module by module behind one long sidebar (five sections, up to 25 links). The owner asked for a
redesign that reads as a finished enterprise product: light and dark themes of equal quality, visible live state,
motion that explains rather than decorates, a new mark, and a Turkish interface next to the English one.

Constraints that did not change:

- UI-005: the overview is built only from real backend data; nothing on it is invented.
- UI-002/UI-003: every data view has loading, empty, and error states; only implemented modules appear.
- Navigation stays permission- and feature-flag-gated (ADR-0010, ADR-0039); the backend still enforces every call.
- No new runtime dependency.

## Decision

**Shell.** An always-dark icon rail lists *areas* (Workspace, Agents, Workflows, Knowledge, Models, Governance,
Settings). The sub-navigation next to it ("Main") lists the active area's items, with the organization and workspace
switchers. A sticky glass top bar carries breadcrumbs, the command palette trigger, control-plane health, pending
approvals, the language switch, and the theme switch. A status line shows the motion switch, version, dependency
latencies from `/api/v1/system/health`, and local time. `buildNavigation` returns areas; `findActive` picks the area
and item owning a path (longest link wins, so detail pages light up their list). Below `lg` the sub-navigation folds
into a sheet with every area; below `md` the rail does too.

**Command palette.** ⌘K / Ctrl+K opens a palette (Radix Dialog, no extra library) with every page the caller can
open, workspace switching, and preferences. It matches the translated and the English label.

**Design system ("Midnight & Paper").** Color carries meaning and nothing else: aqua (`signal`) = live, iris = model
work, amber = waiting on a person, red = failed; everything else is ink and paper. Tokens live in
`src/styles/globals.css` for both themes and map onto the shadcn/ui roles, so existing pages adopt the palette
without edits. Live visualizations sit on a "panel" stage that is dark in both themes.

**Mark.** An "N" drawn as two services joined by one governed link: the aqua diagonal is the control plane between
a request and its outcome. Fixed colors, a compact drawing for 16–24 px (favicon), and an animated variant in the rail.

**Overview.** A greeting and one-sentence summary assembled only from facts the caller can read; the command bar;
the *live platform flow* (the architecture as a diagram where each component shows a real figure — API keys,
members, health, running executions, workflows, gateway requests, knowledge bases, MCP servers, enabled models and
open circuits, pending approvals); KPIs; gateway traffic per UTC day; health of dependencies and model providers;
recent executions; pending approvals; the audit trail; setup or access. Queries the caller cannot read are never
sent; the card says so instead. Paths in the flow animate only toward components with work running now, model
traffic in the last seven days, or decisions waiting.

**Motion.** Entrance (rise, fade, pop, grow), count-up figures, comets along flow edges, and pulses for live state.
A status-line switch pauses ambient motion, and `prefers-reduced-motion` always wins. Count-ups expose the final value
to assistive technology from the start.

**Localization.** English stays the source language (PRD-005). `src/lib/i18n` adds a dictionary keyed by the English
string with `{placeholders}`, plural selection by count, and locale-aware number and relative-time formatting.
Missing entries fall back to English. `i18n-coverage.test.ts` fails when a `t()`/`tp()` literal has no Turkish entry,
and also checks navigation labels, execution statuses, and classifications. Language and motion are persisted as
display preferences (never credentials).

## Alternatives

- **Keep the single sidebar, restyle it.** Cheapest, but 25 links stay in one column and do not scale with modules.
- **i18next / FormatJS.** Mature, but a dependency, message extraction tooling, and ICU syntax for two locales with
  a few hundred strings. The in-house module is ~100 lines and testable; it can be swapped later because call sites
  use English source strings.
- **cmdk for the palette.** Good library, but Radix Dialog plus a listbox covers the need without a dependency.
- **A charting library for the overview.** Not needed for sparklines and seven bars.

## Consequences

- End-to-end tests open modules through the rail and the sub-navigation (`e2e/support/navigation.ts`).
- Every new UI string goes through `t()` and needs a Turkish entry, or the unit tests fail.
- Pages that have not been ported yet still render English text in Turkish mode.

## Trade-offs

- Two clicks instead of one for a module in another area; the palette is the shortcut.
- The flow diagram explains the architecture; it does not trace individual requests (no fabricated per-request data).

## Current implementation status

Done: tokens and themes, mark and favicon, shell (rail, sub-navigation, top bar, palette, status line, mobile sheet),
redesigned overview, i18n core with Turkish for the shell and the overview. Next: port execution detail, workflow
editor, and knowledge Ask to the new components, and translate the remaining pages.
