import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { ErrorNotice } from "../components/Notices";
import { useSession, useSignIn } from "../session";

export function SignIn() {
  const { handler } = useSession();
  const signIn = useSignIn();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  if (handler) return <Navigate to="/" replace />;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    signIn.mutate({ email, password });
  };

  return (
    <main className="sign-in">
      <h1>InsureCo claims</h1>
      <form onSubmit={submit}>
        <label>
          Email
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </label>
        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </label>
        <button type="submit" disabled={signIn.isPending}>
          Sign in
        </button>
        {signIn.error && <ErrorNotice error={signIn.error} />}
      </form>
    </main>
  );
}
