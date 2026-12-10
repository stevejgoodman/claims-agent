import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, type ReactNode } from "react";
import { Navigate, Outlet } from "react-router-dom";
import * as api from "./api";
import { Loading } from "./components/Notices";
import type { Handler } from "./types";

const ME = ["me"];

interface Session {
  handler: Handler | null;
  loading: boolean;
}

const SessionContext = createContext<Session>({ handler: null, loading: true });

export function SessionProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient();
  const me = useQuery({ queryKey: ME, queryFn: api.getMe, retry: false });

  useEffect(
    () => api.onUnauthorized(() => client.setQueryData(ME, null)),
    [client],
  );

  const handler = me.data ?? null;
  return (
    <SessionContext.Provider value={{ handler, loading: me.isPending }}>
      {children}
    </SessionContext.Provider>
  );
}

export const useSession = () => useContext(SessionContext);

export function useSignIn() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ email, password }: { email: string; password: string }) =>
      api.signIn(email, password),
    onSuccess: (handler) => client.setQueryData(ME, handler),
  });
}

export function useSignOut() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: api.signOut,
    onSuccess: () => {
      client.setQueryData(ME, null);
      client.removeQueries({ predicate: (q) => q.queryKey !== ME });
    },
  });
}

export function RequireHandler() {
  const { handler, loading } = useSession();
  if (loading) return <Loading />;
  return handler ? <Outlet /> : <Navigate to="/sign-in" replace />;
}
