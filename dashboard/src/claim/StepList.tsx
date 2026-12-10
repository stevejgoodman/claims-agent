import { SourceLine } from "../components/SourceLine";
import { STEPS, when } from "../format";
import type { Step } from "../types";

const STANDS_OUT = new Set(["refusal", "payment_held", "attempt_failed"]);

export function StepList({ steps }: { steps: Step[] }) {
  if (steps.length === 0) return <p className="empty">No steps yet.</p>;
  return (
    <ol className="steps">
      {steps.map((step) => (
        <li
          key={step.step_id}
          className={`step ${STANDS_OUT.has(step.kind) ? step.kind : ""}`}
        >
          <strong>{STEPS[step.kind]}</strong> {step.line}{" "}
          <span className="source">{when(step.recorded_at)}</span>
          {step.result && <div>Result: {step.result}</div>}
          {step.error && <div>Error: {step.error}</div>}
          {step.sources.map((source) => (
            <div key={source.file}>
              <SourceLine source={source} />
            </div>
          ))}
        </li>
      ))}
    </ol>
  );
}
