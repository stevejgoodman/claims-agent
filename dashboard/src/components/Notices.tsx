import { ApiError } from "../api";

export const Loading = () => <p role="status">Loading…</p>;

/** Shows the app's own sentence for an ApiError (a 403 says what the handler can't do and why). */
export function ErrorNotice({ error }: { error: unknown }) {
  const message =
    error instanceof ApiError ? error.message : "Something went wrong.";
  return (
    <p role="alert" className="error">
      {message}
    </p>
  );
}

export const Empty = ({ children }: { children: string }) => (
  <p className="empty">{children}</p>
);
