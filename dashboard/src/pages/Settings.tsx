import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import * as api from "../api";
import { ErrorNotice, Loading } from "../components/Notices";
import { dollars, when } from "../format";
import { refreshPages } from "../queries";

const ONE_CENT = 0.01;

function ChangeLimit() {
  const client = useQueryClient();
  const [limit, setLimit] = useState("");
  const change = useMutation({
    mutationFn: () => api.changeApprovalLimit(Number(limit)),
    onSuccess: () => setLimit(""),
    onSettled: () => refreshPages(client),
  });
  const valid = Number(limit) >= ONE_CENT;
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        change.mutate();
      }}
    >
      <label>
        New approval limit (US dollars)
        <input
          type="number"
          min={ONE_CENT}
          step="0.01"
          value={limit}
          onChange={(e) => setLimit(e.target.value)}
        />
      </label>
      <button type="submit" disabled={!valid || change.isPending}>
        Change limit
      </button>
      {change.error && <ErrorNotice error={change.error} />}
    </form>
  );
}

export function Settings() {
  const settings = useQuery({
    queryKey: ["settings"],
    queryFn: api.getSettings,
  });

  if (settings.isPending) return <Loading />;
  if (settings.error) return <ErrorNotice error={settings.error} />;

  return (
    <>
      <h1>Settings</h1>
      <p>
        Approval limit: <strong>{dollars(settings.data.approval_limit)}</strong>
      </p>
      <ChangeLimit />
      <h2>Changes</h2>
      <table>
        <thead>
          <tr>
            <th>Limit</th>
            <th>Changed by</th>
            <th>When</th>
          </tr>
        </thead>
        <tbody>
          {settings.data.changes.map((change) => (
            <tr key={`${change.changed_at}-${change.value}`}>
              <td>{dollars(change.value)}</td>
              <td>{change.changed_by_name ?? "Set when seeded"}</td>
              <td>{when(change.changed_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
