import { LockKeyholeIcon, LogOutIcon, MoonIcon, SunIcon } from "lucide-react";
import { useNavigate } from "react-router";

import { Avatar } from "@/components/ui/avatar";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useOrg } from "@/features/organizations/org-context";
import { logout } from "@/lib/auth/actions";
import { useAuthStore } from "@/lib/auth/store";
import { useThemeStore } from "@/lib/theme";
import { toastError } from "@/lib/toast";
import { cn } from "@/lib/utils";

export function UserMenu({ collapsed = false }: { collapsed?: boolean }) {
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const { theme, toggle } = useThemeStore();
  const { orgPath } = useOrg();
  if (!user) return null;

  async function signOut() {
    try {
      await logout();
    } catch (error) {
      toastError(error, "Signed out locally; the server session could not be revoked");
    }
    void navigate("/login", { replace: true });
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label="Account menu"
        className={cn(
          "flex w-full items-center gap-2.5 rounded-lg p-1.5 text-left transition-colors hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
          collapsed && "justify-center",
        )}
      >
        <Avatar name={user.display_name || user.email} />
        {!collapsed && (
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-medium">{user.display_name}</span>
            <span className="block truncate text-xs text-muted-foreground">{user.email}</span>
          </span>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" side="top" className="w-60">
        <DropdownMenuLabel className="truncate">{user.email}</DropdownMenuLabel>
        <DropdownMenuItem onSelect={() => void navigate(orgPath("settings/security"))}>
          <LockKeyholeIcon /> Profile & security
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={toggle}>
          {theme === "dark" ? <SunIcon /> : <MoonIcon />}
          {theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem variant="destructive" onSelect={() => void signOut()}>
          <LogOutIcon /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
