import { dollars, seconds } from "../format";
import type { AttemptPage } from "../types";

export const TraceId = ({ id }: { id: string }) => (
  <small className="trace">trace {id}</small>
);

export const AttemptLine = ({ attempt }: { attempt: AttemptPage }) => (
  <>
    Attempt {attempt.number}: {attempt.state}
    {attempt.error && ` (${attempt.error})`}, {dollars(attempt.cost)},{" "}
    {seconds(attempt.seconds)} <TraceId id={attempt.trace_id} />
  </>
);

export function AttemptList({ attempts }: { attempts: AttemptPage[] }) {
  return (
    <ul>
      {attempts.map((attempt) => (
        <li key={attempt.attempt_id}>
          <AttemptLine attempt={attempt} />
        </li>
      ))}
    </ul>
  );
}
