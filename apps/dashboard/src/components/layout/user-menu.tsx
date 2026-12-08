import { LanguagesIcon, LockKeyholeIcon, LogOutIcon, MoonIcon, SunIcon } from "lucide-react";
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
import { useI18n } from "@/lib/i18n";
import { usePreferencesStore } from "@/lib/preferences";
import { useThemeStore } from "@/lib/theme";
import { toastError } from "@/lib/toast";
import { cn } from "@/lib/utils";

export function UserMenu({ variant = "full" }: { variant?: "rail" | "full" }) {
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const { theme, toggle } = useThemeStore();
  const { locale, setLocale } = usePreferencesStore();
  const { orgPath } = useOrg();
  const { t } = useI18n();
  if (!user) return null;
  const name = user.display_name || user.email;

  async function signOut() {
    try {
      await logout();
    } catch (error) {
      toastError(error, t("Signed out locally; the server session could not be revoked"));
    }
    void navigate("/login", { replace: true });
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label="Account menu"
        className={cn(
          "flex items-center gap-2.5 rounded-full text-left transition-colors focus-visible:ring-2 focus-visible:ring-iris-dot focus-visible:outline-none",
          variant === "full" && "w-full rounded-lg p-1.5 hover:bg-sidebar-accent",
        )}
      >
        <Avatar
          name={name}
          className={cn(
            variant === "rail" &&
              "border-white/15 bg-white/10 text-[var(--rail-active)] transition-colors hover:bg-white/15",
          )}
        />
        {variant === "full" && (
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-medium">{user.display_name}</span>
            <span className="block truncate text-xs text-muted-foreground">{user.email}</span>
          </span>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" side={variant === "rail" ? "right" : "top"} className="w-64">
        <DropdownMenuLabel className="space-y-0.5">
          <span className="block truncate text-sm">{user.display_name}</span>
          <span className="block truncate text-xs font-normal text-muted-foreground">
            {user.email}
          </span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => void navigate(orgPath("settings/security"))}>
          <LockKeyholeIcon /> {t("Profile & security")}
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={toggle}>
          {theme === "dark" ? <SunIcon /> : <MoonIcon />}
          {theme === "dark" ? t("Switch to light mode") : t("Switch to dark mode")}
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => setLocale(locale === "en" ? "tr" : "en")}>
          <LanguagesIcon /> {locale === "en" ? "Türkçe" : "English"}
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem variant="destructive" onSelect={() => void signOut()}>
          <LogOutIcon /> {t("Sign out")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
