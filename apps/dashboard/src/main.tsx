import "@/styles/globals.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter } from "react-router";
import { RouterProvider } from "react-router/dom";

import { AppProviders } from "@/app/providers";
import { routes } from "@/app/routes";
import { applyTheme, useThemeStore } from "@/lib/theme";

applyTheme(useThemeStore.getState().theme);

const router = createBrowserRouter(routes);
const container = document.getElementById("root");
if (!container) throw new Error("Root element #root not found");

createRoot(container).render(
  <StrictMode>
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>
  </StrictMode>,
);
