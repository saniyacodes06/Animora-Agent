import type { RunRef } from "../App";
import type { RunRow, RunStatus } from "../types";

export function StatusBadge({ status }: { status: RunStatus }) {
  return <span className={`badge ${status}`}>{status.replace("_", " ")}</span>;
}

export const usd = (v: number | null | undefined) => (v == null ? "" : `$${v.toFixed(5)}`);
export const inr = (v: number | null | undefined) => (v == null ? "" : `Rs ${v.toFixed(3)}`);

// run_id starts with YYYYMMDDTHHMMSS (local time of the backend).
function runTime(runId: string): string {
  const m = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})/.exec(runId);
  return m ? `${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]}:${m[6]}` : runId;
}

interface Props {
  runs: RunRow[];
  selected: RunRef | null;
  onSelect: (ref: RunRef) => void;
}

export default function RunList({ runs, selected, onSelect }: Props) {
  if (runs.length === 0) return <p className="muted">No runs yet. Start one from the Questions panel.</p>;
  return (
    <table>
      <thead>
        <tr>
          <th>Run ID</th>
          <th>Question</th>
          <th>Config</th>
          <th>Status</th>
          <th>Cost USD</th>
          <th>Cost INR</th>
          <th>Started</th>
        </tr>
      </thead>
      <tbody>
        {runs.map((r) => (
          <tr
            key={`${r.question_id}/${r.run_id}`}
            className={`clickable ${selected?.runId === r.run_id && selected.questionId === r.question_id ? "selected" : ""}`}
            onClick={() => onSelect({ questionId: r.question_id, runId: r.run_id })}
            tabIndex={0}
            onKeyDown={(e) => e.key === "Enter" && onSelect({ questionId: r.question_id, runId: r.run_id })}
          >
            <td className="mono">
              {r.run_id}
              {r.fake && <span className="tag">fake</span>}
            </td>
            <td className="mono">{r.question_id}</td>
            <td>{r.config}</td>
            <td>
              <StatusBadge status={r.status} />
            </td>
            <td>{usd(r.total_cost_usd)}</td>
            <td>{inr(r.total_cost_inr)}</td>
            <td>{runTime(r.run_id)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
