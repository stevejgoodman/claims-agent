import { useMutation, useQueryClient } from "@tanstack/react-query";
import * as api from "../api";
import { ErrorNotice } from "../components/Notices";
import { dollars } from "../format";
import { refreshPages } from "../queries";

export function SignOff({
  claimId,
  amount,
}: {
  claimId: string;
  amount: number;
}) {
  const client = useQueryClient();
  const signOff = useMutation({
    mutationFn: () => api.signOff(claimId),
    onSettled: () => refreshPages(client),
  });
  return (
    <div>
      <button onClick={() => signOff.mutate()} disabled={signOff.isPending}>
        Sign off {dollars(amount)}
      </button>
      {signOff.error && <ErrorNotice error={signOff.error} />}
    </div>
  );
}
