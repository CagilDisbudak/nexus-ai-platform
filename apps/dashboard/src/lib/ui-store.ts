import { create } from "zustand";

interface UiState {
  sidebarCollapsed: boolean;
  /** Last workspace slug visited per organization (memory only). */
  lastWorkspace: Record<string, string>;
  toggleSidebar: () => void;
  rememberWorkspace: (organizationId: string, workspaceSlug: string) => void;
}

export const useUiStore = create<UiState>()((set) => ({
  sidebarCollapsed: false,
  lastWorkspace: {},
  toggleSidebar: () => set((state) => ({ sidebarCollapsed: !state.sidebarCollapsed })),
  rememberWorkspace: (organizationId, workspaceSlug) =>
    set((state) =>
      state.lastWorkspace[organizationId] === workspaceSlug
        ? state
        : { lastWorkspace: { ...state.lastWorkspace, [organizationId]: workspaceSlug } },
    ),
}));
