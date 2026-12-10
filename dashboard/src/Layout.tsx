import { NavLink, Outlet } from "react-router-dom";
import { useSession, useSignOut } from "./session";

export function Layout() {
  const { handler } = useSession();
  const signOut = useSignOut();
  return (
    <>
      <header>
        <nav>
          <NavLink to="/" end>
            Queue
          </NavLink>
          <NavLink to="/dispatch">Latest dispatch</NavLink>
          <NavLink to="/scoreboard">Scoreboard</NavLink>
          <NavLink to="/settings">Settings</NavLink>
        </nav>
        <span>
          {handler?.name}{" "}
          <button onClick={() => signOut.mutate()}>Sign out</button>
        </span>
      </header>
      <main>
        <Outlet />
      </main>
    </>
  );
}
