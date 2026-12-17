// Phase 2 view of one run: start the scene plan or render, then show G2, the plan and the scene videos.
import { useState } from "react";
import { api } from "../api";
import type { GateResult, RunDetail } from "../types";
import { IssueList } from "./RunDetail";

interface Props {
  detail: RunDetail;
  onError: (message: string) => void;
}

const passed = (g: GateResult | undefined) => (g?.after ?? g?.before) != null && (g?.after ?? g?.before)!.length === 0;

export default function ScenePanel({ detail, onError }: Props) {
  const { summary: s, gates, scene_plan: plan, renders } = detail;
  const [busy, setBusy] = useState(false);
  const canPlan = passed(gates?.G1);
  const canRender = canPlan && passed(gates?.G2);

  // Status flips to "running" on the server; the polled run list then reloads this view.
  const start = (stage: "plan" | "render") => {
    setBusy(true);
    api
      .startStage(s.question_id, s.run_id, stage)
      .catch((e: Error) => onError(`Could not start ${stage}: ${e.message}`))
      .finally(() => setBusy(false));
  };

  if (!canPlan) return null;
  const byScene = new Map((renders?.scenes ?? []).map((r) => [r.scene_id, r]));

  return (
    <>
      <h3>Phase 2: scenes</h3>
      <p>
        <button disabled={busy} onClick={() => start("plan")}>
          {plan ? "Re-plan scenes" : "Plan scenes"}
        </button>{" "}
        <button disabled={busy || !canRender} onClick={() => start("render")}
          title={canRender ? "" : "The scene plan must pass G2 first"}>
          {renders ? "Re-render" : "Render scenes"}
        </button>
        {s.fake && <span className="muted"> Fake LLM: uses the hand-written script and plan in data/scripts/ when present, else placeholder cards.</span>}
      </p>

      {renders?.preview && (
        <>
          <h4>Preview (all scenes joined, no audio yet)</h4>
          <video controls width={720} src={api.renderUrl(s.question_id, s.run_id, "preview")} />
        </>
      )}

      {gates?.G2 && (
        <>
          <h4>Gate G2 before repair</h4>
          {gates.G2.before ? <IssueList issues={gates.G2.before} /> : <p className="muted">Not run.</p>}
          <h4>Gate G2 after repair</h4>
          {gates.G2.after ? <IssueList issues={gates.G2.after} /> : <p className="muted">No repair needed or not run.</p>}
        </>
      )}

      {plan && (
        <table className="beats">
          <thead>
            <tr>
              <th>Scene</th>
              <th>Beats</th>
              <th>Template</th>
              <th>Seconds</th>
              <th>Params</th>
              <th>Video</th>
            </tr>
          </thead>
          <tbody>
            {plan.scenes.map((sc) => {
              const r = byScene.get(sc.id);
              return (
                <tr key={sc.id}>
                  <td className="mono">{sc.id}</td>
                  <td className="mono">{sc.beat_ids.join(", ")}</td>
                  <td>{sc.template}</td>
                  <td>{sc.duration_hint_seconds?.toFixed(1) ?? ""}</td>
                  <td className="mono params">{JSON.stringify(sc.params, null, 1)}</td>
                  <td>
                    {r?.ok && (
                      <video controls preload="none" width={320} src={api.renderUrl(s.question_id, s.run_id, sc.id)}
                        aria-label={`Rendered scene ${sc.id}`} />
                    )}
                    {r && !r.ok && <span className="fail">Render failed</span>}
                    {r?.repaired && <span className="tag">repaired</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </>
  );
}
