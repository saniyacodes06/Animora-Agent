import { useEffect, useState } from "react";
import { api } from "../api";
import type { RunRef } from "../App";
import type { FinalAnswer, Issue, RunDetail as Detail, RunStatus } from "../types";
import { StatusBadge, inr, usd } from "./RunList";
import ScenePanel from "./ScenePanel";

interface Props {
  runRef: RunRef;
  status: RunStatus | undefined; // from the polled run list; reload when it changes
  onError: (message: string) => void;
}

function answerText(a: FinalAnswer | null | undefined): string {
  if (!a) return "none";
  if (a.label != null) return `Option ${a.label}`;
  return a.value != null ? String(a.value) : "none";
}

export function IssueList({ issues }: { issues: Issue[] }) {
  if (issues.length === 0) return <p className="pass">Pass: no issues.</p>;
  return (
    <ul className="issues">
      {issues.map((i, n) => (
        <li key={n}>
          <span className="mono">[{i.target}]</span> {i.problem}
          <div className="hint">Fix hint: {i.fix_hint}</div>
        </li>
      ))}
    </ul>
  );
}

export default function RunDetail({ runRef, status, onError }: Props) {
  const [detail, setDetail] = useState<Detail | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .run(runRef.questionId, runRef.runId)
      .then((d) => !cancelled && setDetail(d))
      .catch((e: Error) => !cancelled && onError(`Could not load run ${runRef.runId}: ${e.message}`));
    return () => {
      cancelled = true;
    };
  }, [runRef.questionId, runRef.runId, status, onError]);

  if (!detail) return <p className="muted">Loading {runRef.runId}...</p>;
  const { summary: s, script, gates } = detail;

  return (
    <div className="detail">
      <p>
        <span className="mono">{s.question_id} / {s.run_id}</span> <StatusBadge status={s.status} /> Config {s.config}
        {s.fake && <span className="tag">fake LLM</span>}
        {s.models_verified === false && <span className="tag warn">models UNVERIFIED</span>}
      </p>

      {s.status === "running" && <p className="muted">This run is still in progress. The page refreshes every 3 seconds.</p>}
      {s.status === "needs_review" && (
        <div className="banner review">
          <strong>Needs human review.</strong>{" "}
          {s.last_stage === "render"
            ? "Some scenes still failed to render after one repair."
            : `Gate ${s.last_stage === "scene_plan" ? "G2 (scene plan)" : "G1 (script)"} still failed after one repair round.`}{" "}
          The issues below must be checked by a person before this is used.
        </div>
      )}
      {s.status === "failed" && (
        <div className="banner failed">
          <strong>Run failed</strong> with a hard error. See the issues below and the files in the run folder.
        </div>
      )}

      {s.status !== "running" && (
        <>
          <h3>Result</h3>
          <dl>
            <dt>Final answer</dt>
            <dd>{answerText(s.final_answer)}</dd>
            <dt>Calls</dt>
            <dd>{s.total_calls}</dd>
            <dt>Cost</dt>
            <dd>
              {usd(s.total_cost_usd)} / {inr(s.total_cost_inr)}
            </dd>
            <dt>Time</dt>
            <dd>{s.total_seconds} s</dd>
            <dt>Models</dt>
            <dd className="mono">{Object.values(s.models ?? {}).join(", ")}</dd>
            <dt>Prompts</dt>
            <dd className="mono">{(s.prompts ?? []).map((p) => `${p.name} ${p.version}`).join(", ")}</dd>
          </dl>

          <h3>Remaining issues</h3>
          <IssueList issues={s.issues ?? []} />

          <h3>Gate G1</h3>
          <h4>Before repair</h4>
          {gates?.G1.before ? <IssueList issues={gates.G1.before} /> : <p className="muted">Not run.</p>}
          <h4>After repair</h4>
          {gates?.G1.after ? <IssueList issues={gates.G1.after} /> : <p className="muted">No repair needed or not run.</p>}
        </>
      )}

      {s.status !== "running" && <ScenePanel detail={detail} onError={onError} />}

      {script && (
        <>
          <h3>
            Script{detail.original_script ? " (after repair)" : ""}: {script.beats.length} beats,{" "}
            {script.beats.reduce((n, b) => n + (b.word_count ?? 0), 0)} words, target {script.target_seconds} s
          </h3>
          <table className="beats">
            <thead>
              <tr>
                <th>ID</th>
                <th>Kind</th>
                <th>Step</th>
                <th>Narration</th>
                <th>Visual</th>
                <th>Formula refs</th>
              </tr>
            </thead>
            <tbody>
              {script.beats.map((b) => (
                <tr key={b.id}>
                  <td className="mono">{b.id}</td>
                  <td>{b.kind}</td>
                  <td>{b.step_ref ?? ""}</td>
                  <td>
                    {b.narration}
                    {b.on_screen && <div className="onscreen">On screen: {b.on_screen}</div>}
                  </td>
                  <td>{b.visual}</td>
                  <td className="mono">{b.formula_refs.join("; ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
