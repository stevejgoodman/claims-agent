import type { Source } from "../types";

export const SourceLine = ({ source }: { source: Source }) => (
  <span className="source">
    {source.file} · {source.system} · {source.owner} · reviewed{" "}
    {source.reviewed}
  </span>
);
