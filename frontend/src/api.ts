import type { QuestionRow, RunDetail, RunRow, StartRunResponse } from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...init });
  } catch (e) {
    throw new Error(`Cannot reach the backend (${path}): ${(e as Error).message}`);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      // body was not JSON; keep the status text
    }
    throw new Error(`${res.status} ${detail}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  questions: () => request<QuestionRow[]>("/api/questions"),
  runs: () => request<RunRow[]>("/api/runs"),
  run: (questionId: string, runId: string) =>
    request<RunDetail>(`/api/runs/${encodeURIComponent(questionId)}/${encodeURIComponent(runId)}`),
  startRun: (questionId: string, fake: boolean) =>
    request<StartRunResponse>("/api/runs", {
      method: "POST",
      body: JSON.stringify({ question_id: questionId, fake }),
    }),
  startStage: (questionId: string, runId: string, stage: "plan" | "render") =>
    request<StartRunResponse>(
      `/api/runs/${encodeURIComponent(questionId)}/${encodeURIComponent(runId)}/${stage}`,
      { method: "POST" },
    ),
  renderUrl: (questionId: string, runId: string, sceneId: string) =>
    `/api/runs/${encodeURIComponent(questionId)}/${encodeURIComponent(runId)}/renders/${encodeURIComponent(sceneId)}.mp4`,
};
