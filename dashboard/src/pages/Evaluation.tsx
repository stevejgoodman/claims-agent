import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import * as api from "../api";
import { RunBanner } from "../components/Badges";
import { ErrorNotice, Loading } from "../components/Notices";
import { MeasuresList, ScoredClaims } from "../components/RunTables";
import { dollars, seconds } from "../format";
import { whileRunning } from "../polling";

export function Evaluation() {
  const id = Number(useParams().id);
  const evaluation = useQuery({
    queryKey: ["evaluation", id],
    queryFn: () => api.getEvaluation(id),
    refetchInterval: (query) => whileRunning(query.state.data?.run),
  });

  if (evaluation.isPending) return <Loading />;
  if (evaluation.error) return <ErrorNotice error={evaluation.error} />;

  const { run, claims, cost, seconds: time } = evaluation.data;
  return (
    <>
      <h1>Evaluation {run.run_id}</h1>
      <RunBanner run={run} />
      <p>
        Model cost {dollars(cost)}, time {seconds(time)}.
      </p>
      {run.measures && <MeasuresList measures={run.measures} />}
      <ScoredClaims claims={claims} />
    </>
  );
}
