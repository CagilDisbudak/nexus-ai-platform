import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { PublicOnlyRoute, RequireAuth } from "@/features/auth/guards";
import { useAuthStore } from "@/lib/auth/store";
import { LocationProbe, renderRoutes, testUser } from "@/test/utils";

const routes = [
  {
    element: <PublicOnlyRoute />,
    children: [{ path: "login", element: <LocationProbe /> }],
  },
  {
    element: <RequireAuth />,
    children: [
      { index: true, element: <p>Home</p> },
      { path: "o/:orgSlug/members", element: <p>Members page</p> },
    ],
  },
];

describe("route guards", () => {
  beforeEach(() => {
    useAuthStore.setState({ status: "anonymous", accessToken: null, user: null });
  });

  it("redirects anonymous users to the login page and preserves the destination", async () => {
    renderRoutes(routes, "/o/acme/members?tab=roles");
    expect(await screen.findByTestId("location")).toHaveTextContent(
      "/login?next=%2Fo%2Facme%2Fmembers%3Ftab%3Droles",
    );
    expect(screen.queryByText("Members page")).not.toBeInTheDocument();
  });

  it("renders protected routes for authenticated users", async () => {
    useAuthStore.setState({ status: "authenticated", accessToken: "token", user: testUser });
    renderRoutes(routes, "/o/acme/members");
    expect(await screen.findByText("Members page")).toBeInTheDocument();
  });

  it("sends authenticated users away from the login page without honouring external redirects", async () => {
    useAuthStore.setState({ status: "authenticated", accessToken: "token", user: testUser });
    renderRoutes(routes, "/login?next=%2F%2Fevil.example");
    expect(await screen.findByText("Home")).toBeInTheDocument();
  });
});
