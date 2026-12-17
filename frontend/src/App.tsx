import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import QuestionList from "./components/QuestionList";
import RunDetail from "./components/RunDetail";
import RunList from "./components/RunList";
import type { QuestionRow, RunRow } from "./types";

export interface RunRef {
  questionId: string;
  runId: string;
}

export default function App() {
  const [questions, setQuestions] = useState<QuestionRow[]>([]);
  const [runs, setRuns] = useState<RunRow[]>([]);
  const [selected, setSelected] = useState<RunRef | null>(null);
  const [fake, setFake] = useState(true); // no LLM calls until real testing starts
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [q, r] = await Promise.all([api.questions(), api.runs()]);
      setQuestions(q);
      setRuns(r);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Poll every 3 s while any run is still running.
  const anyRunning = runs.some((r) => r.status === "running");
  useEffect(() => {
    if (!anyRunning) return;
    const timer = setInterval(() => void refresh(), 3000);
    return () => clearInterval(timer);
  }, [anyRunning, refresh]);

  const start = async (questionId: string) => {
    try {
      const res = await api.startRun(questionId, fake);
      setSelected({ questionId, runId: res.run_id });
      await refresh();
    } catch (e) {
      setError(`Could not start a run for ${questionId}: ${(e as Error).message}`);
    }
  };

  const selectedRun = selected ? runs.find((r) => r.run_id === selected.runId) : undefined;

  return (
    <main>
      <header>
        <h1>JEE explainer: Phase 1 run viewer</h1>
        <label className="fake-toggle">
          <input type="checkbox" checked={fake} onChange={(e) => setFake(e.target.checked)} />
          Fake LLM (no network, no cost)
        </label>
      </header>
      {error && (
        <div className="error" role="alert">
          <strong>Error:</strong> {error}
          <button onClick={() => setError(null)}>Dismiss</button>
        </div>
      )}
      <div className="layout">
        <section className="panel">
          <h2>Questions</h2>
          <QuestionList questions={questions} runs={runs} onRun={start} />
        </section>
        <section className="panel">
          <h2>Runs</h2>
          <RunList runs={runs} selected={selected} onSelect={setSelected} />
        </section>
        <section className="panel wide">
          <h2>Run detail</h2>
          {selected ? (
            <RunDetail
              key={selected.runId}
              runRef={selected}
              status={selectedRun?.status}
              onError={setError}
            />
          ) : (
            <p className="muted">Select a run to see its script and gate results.</p>
          )}
        </section>
      </div>
    </main>
  );
}
