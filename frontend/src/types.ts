// Mirrors the backend API responses (backend/src/jee_explainer/api.py and runs.py).

export type RunStatus = "running" | "ok" | "needs_review" | "failed";

export interface QuestionRow {
  id: string;
  subject: string;
  exam: string;
  difficulty: string;
  config: string;
  last_run_status: RunStatus | null;
}

export interface RunRow {
  run_id: string;
  question_id: string;
  config: string;
  status: RunStatus;
  fake: boolean;
  total_calls: number | null;
  total_cost_usd: number | null;
  total_cost_inr: number | null;
  total_seconds: number | null;
}

export interface StartRunResponse {
  run_id: string;
  question_id: string;
  status: "running";
}

export interface Issue {
  target: string;
  problem: string;
  fix_hint: string;
}

export interface FinalAnswer {
  label: string | null;
  value: number | null;
}

export interface StageSummary {
  name: string;
  model: string;
  calls: number;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  cost_inr: number;
  seconds: number;
  cache_hits: number;
}

export interface RunSummary extends RunRow {
  last_stage?: "scene_plan" | "render";
  models_verified: boolean;
  models: Record<string, string>;
  prompts: { name: string; version: string }[];
  stages: StageSummary[];
  final_answer: FinalAnswer | null;
  issues: Issue[];
}

export interface Beat {
  id: string;
  kind: string;
  narration: string;
  on_screen: string;
  visual: string;
  step_ref: number | null;
  formula_refs: string[];
  word_count?: number;
}

export interface Script {
  question_id: string;
  config: string;
  target_seconds: number;
  final_answer: FinalAnswer;
  beats: Beat[];
}

export interface GateResult {
  before: Issue[] | null;
  after: Issue[] | null;
}

export interface Gates {
  G1: GateResult;
  G2?: GateResult;
}

export interface Scene {
  id: string;
  beat_ids: string[];
  template: string;
  params: Record<string, unknown>;
  duration_hint_seconds?: number;
}

export interface ScenePlan {
  question_id: string;
  scenes: Scene[];
}

export interface RenderResult {
  scene_id: string;
  ok: boolean;
  path: string | null;
  cache_hit: boolean;
  seconds: number;
  error: string | null;
  repaired: boolean;
}

export interface RunDetail {
  summary: RunSummary;
  script: Script | null;
  original_script: Script | null;
  gates: Gates | null;
  scene_plan: ScenePlan | null;
  original_scene_plan: ScenePlan | null;
  renders: { scenes: RenderResult[]; render_fixes: Record<string, unknown>; preview?: string | null } | null;
}
