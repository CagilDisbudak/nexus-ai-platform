import { create } from "zustand";

interface UiState {
  /** Hides the contextual sub-navigation next to the rail. */
  sidebarCollapsed: boolean;
  /** Last workspace slug visited per organization (memory only). */
  lastWorkspace: Record<string, string>;
  /** The ⌘K command palette. */
  paletteOpen: boolean;
  toggleSidebar: () => void;
  rememberWorkspace: (organizationId: string, workspaceSlug: string) => void;
  setPaletteOpen: (open: boolean) => void;
}

export const useUiStore = create<UiState>()((set) => ({
  sidebarCollapsed: false,
  lastWorkspace: {},
  paletteOpen: false,
  toggleSidebar: () => set((state) => ({ sidebarCollapsed: !state.sidebarCollapsed })),
  rememberWorkspace: (organizationId, workspaceSlug) =>
    set((state) =>
      state.lastWorkspace[organizationId] === workspaceSlug
        ? state
        : { lastWorkspace: { ...state.lastWorkspace, [organizationId]: workspaceSlug } },
    ),
  setPaletteOpen: (paletteOpen) => set({ paletteOpen }),
}));
