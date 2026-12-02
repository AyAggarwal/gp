import { useEffect, useState } from "react";
import {
  Link,
  Outlet,
  RouterProvider,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router";
import type { User } from "oidc-client-ts";
import { Button } from "@/components/ui/button";
import { currentUser, signIn, signOut } from "@/lib/auth";
import { Home } from "@/pages/Home";
import { Reviews } from "@/pages/Reviews";
import { Tasks } from "@/pages/Tasks";

// The shell: a top bar, then the page. Every app is a route under it.
function Shell() {
  return (
    <div className="min-h-screen">
      <header className="flex items-center gap-6 border-b bg-card px-6 py-3">
        <Link to="/" className="font-semibold">
          GP
        </Link>
        <nav className="flex gap-4 text-sm text-muted-foreground">
          <Link to="/reviews" className="[&.active]:text-foreground">
            Reviews
          </Link>
          <Link to="/tasks" className="[&.active]:text-foreground">
            Tasks
          </Link>
        </nav>
        <Button variant="ghost" size="sm" className="ml-auto" onClick={() => void signOut()}>
          Sign out
        </Button>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-6">
        <Outlet />
      </main>
    </div>
  );
}

const root = createRootRoute({ component: Shell });
const router = createRouter({
  routeTree: root.addChildren([
    createRoute({ getParentRoute: () => root, path: "/", component: Home }),
    createRoute({ getParentRoute: () => root, path: "/reviews", component: Reviews }),
    createRoute({ getParentRoute: () => root, path: "/tasks", component: Tasks }),
  ]),
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}

export function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  useEffect(() => {
    currentUser().then(setUser, () => setUser(null));
  }, []);
  if (user === undefined) return null;
  if (user === null) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Button onClick={() => void signIn()}>Sign in with Microsoft</Button>
      </div>
    );
  }
  return <RouterProvider router={router} />;
}
