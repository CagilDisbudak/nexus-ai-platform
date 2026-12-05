import { Toaster as Sonner } from "sonner";

import { useThemeStore } from "@/lib/theme";

export function Toaster() {
  const theme = useThemeStore((state) => state.theme);
  return (
    <Sonner
      theme={theme}
      position="bottom-right"
      closeButton
      toastOptions={{
        classNames: {
          toast: "!border-border !bg-popover !text-popover-foreground",
          description: "!text-muted-foreground",
        },
      }}
    />
  );
}
