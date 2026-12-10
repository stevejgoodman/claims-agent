import { SourceLine } from "../components/SourceLine";
import type { ContextFile } from "../types";

export function ContextUsed({ files }: { files: ContextFile[] }) {
  return (
    <section>
      <h2>Context used</h2>
      {files.length === 0 ? (
        <p className="empty">Nothing looked up.</p>
      ) : (
        files.map((file) => (
          <div key={file.file}>
            <h3>{file.file}</h3>
            <SourceLine source={file} />
            <ul>
              {file.found_by.map((found) => (
                <li key={found}>{found}</li>
              ))}
            </ul>
          </div>
        ))
      )}
    </section>
  );
}
