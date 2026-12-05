import { api } from "@/lib/api/endpoints";
import type { TokenResponse } from "@/lib/api/types";
import { useAuthStore } from "@/lib/auth/store";
import { queryClient } from "@/lib/query-client";

export function acceptTokens(tokens: TokenResponse): void {
  useAuthStore.getState().setSession(tokens.access_token, tokens.user);
}

/** Revoke the server session (best effort), then forget all client-side state. */
export async function logout(): Promise<void> {
  try {
    await api.logout();
  } finally {
    useAuthStore.getState().clear();
    queryClient.clear();
  }
}
