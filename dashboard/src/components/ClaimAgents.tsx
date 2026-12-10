const FEWEST = 1;
const MOST = 25;
export const DEFAULT_AGENTS = 3;

export const validAgents = (count: number) =>
  Number.isInteger(count) && count >= FEWEST && count <= MOST;

interface Props {
  value: number;
  onChange: (count: number) => void;
}

export const ClaimAgentsInput = ({ value, onChange }: Props) => (
  <label>
    Claim agents at once
    <input
      type="number"
      min={FEWEST}
      max={MOST}
      value={Number.isNaN(value) ? "" : value}
      onChange={(e) => onChange(e.target.valueAsNumber)}
    />
  </label>
);
