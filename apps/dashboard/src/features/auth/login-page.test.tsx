import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { LoginPage } from "@/features/auth/login-page";
import { useAuthStore } from "@/lib/auth/store";
import {
  jsonResponse,
  LocationProbe,
  mockFetch,
  problemResponse,
  renderRoutes,
  tokenResponse,
} from "@/test/utils";

const routes = [
  { path: "login", element: <LoginPage /> },
  { path: "*", element: <LocationProbe /> },
];

async function submitCredentials(email: string, password: string) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Email"), email);
  await user.type(screen.getByLabelText("Password"), password);
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("LoginPage", () => {
  beforeEach(() => {
    useAuthStore.setState({ status: "anonymous", accessToken: null, user: null });
  });

  it("shows the API's generic authentication error", async () => {
    mockFetch(() =>
      problemResponse(401, {
        code: "authentication_failed",
        title: "Authentication required",
        detail: "Invalid email or password.",
        correlation_id: "corr-login-1",
      }),
    );
    renderRoutes(routes, "/login");

    await submitCredentials("ada@example.com", "wrong-password-123");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Invalid email or password.");
    expect(alert).toHaveTextContent("corr-login-1");
    expect(useAuthStore.getState().status).toBe("anonymous");
  });

  it("renders field errors next to the field", async () => {
    mockFetch(() =>
      problemResponse(400, {
        code: "validation_error",
        title: "Validation failed",
        detail: "One or more fields are invalid.",
        errors: [{ field: "email", code: "invalid", message: "Enter a valid email address." }],
      }),
    );
    renderRoutes(routes, "/login");

    await submitCredentials("not-an-email@x", "whatever-password");

    expect(await screen.findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveAttribute("aria-invalid", "true");
  });

  it("stores the session in memory and follows a safe next parameter", async () => {
    mockFetch(() => jsonResponse(tokenResponse("access-123")));
    renderRoutes(routes, "/login?next=%2Fo%2Facme%2Fmembers");

    await submitCredentials("ada@example.com", "correct-horse-battery-staple");

    expect(await screen.findByTestId("location")).toHaveTextContent("/o/acme/members");
    expect(useAuthStore.getState()).toMatchObject({
      status: "authenticated",
      accessToken: "access-123",
    });
    expect(window.localStorage.getItem("nexus.theme") ?? "").not.toContain("access-123");
  });
});
