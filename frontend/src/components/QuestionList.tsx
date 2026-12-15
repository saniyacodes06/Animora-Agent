import type { QuestionRow, RunRow } from "../types";
import { StatusBadge } from "./RunList";

interface Props {
  questions: QuestionRow[];
  runs: RunRow[];
  onRun: (questionId: string) => void;
}

export default function QuestionList({ questions, runs, onRun }: Props) {
  if (questions.length === 0) return <p className="muted">No questions loaded.</p>;
  const running = new Set(runs.filter((r) => r.status === "running").map((r) => r.question_id));
  return (
    <table>
      <thead>
        <tr>
          <th>ID</th>
          <th>Subject</th>
          <th>Exam</th>
          <th>Difficulty</th>
          <th>Config</th>
          <th>Last run</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {questions.map((q) => (
          <tr key={q.id}>
            <td className="mono">{q.id}</td>
            <td>{q.subject}</td>
            <td>{q.exam}</td>
            <td>{q.difficulty}</td>
            <td>{q.config}</td>
            <td>{q.last_run_status ? <StatusBadge status={q.last_run_status} /> : <span className="muted">none</span>}</td>
            <td>
              <button onClick={() => onRun(q.id)} disabled={running.has(q.id)}>
                {running.has(q.id) ? "Running" : "Run"}
              </button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
