import { useQuery } from "@tanstack/react-query";
import * as api from "../api";
import { RunBanner } from "../components/Badges";
import { Empty, ErrorNotice, Loading } from "../components/Notices";
import { RunClaims, SummaryView } from "../components/RunTables";
import { dollars, seconds } from "../format";
import { whileRunning } from "../polling";

export function LatestDispatch() {
  const latest = useQuery({
    queryKey: ["latest-dispatch"],
    queryFn: api.getLatestDispatch,
    refetchInterval: (query) => whileRunning(query.state.data?.run),
  });

  if (latest.isPending) return <Loading />;
  if (latest.error) return <ErrorNotice error={latest.error} />;
  if (latest.data === null)
    return (
      <>
        <h1>Latest dispatch</h1>
        <Empty>No dispatch has been started yet.</Empty>
      </>
    );

  const { run, claims, cost, seconds: time } = latest.data;
  return (
    <>
      <h1>Latest dispatch</h1>
      <RunBanner run={run} />
      <p>
        Model cost {dollars(cost)}, time {seconds(time)}.
      </p>
      <RunClaims claims={claims} />
      {run.summary && <SummaryView summary={run.summary} />}
    </>
  );
}
