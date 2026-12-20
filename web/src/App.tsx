import { useEffect, useMemo, useState } from "react";

type Question = {
  id: string;
  set?: string;
  paper: string;
  question_number: string;
  topics: string[];
  subject: "physics" | "chemistry" | "maths";
  exam: "main" | "advanced";
  difficulty: "easy" | "medium" | "hard";
  text: string;
  options: { label: string; text: string }[];
  answer: { label: string | null; value: number | null; tolerance?: number };
  figure?: string;
  video?: string;
  captions?: string;
};

const SUBJECTS = ["all", "physics", "chemistry", "maths"] as const;
const EXAMS = ["all", "main", "advanced"] as const;
const LEVELS = ["all", "easy", "medium", "hard"] as const;
/** The public site (vite --mode library) has no video server: the library only. */
const LIBRARY_ONLY = import.meta.env.MODE === "library";
/** Two lists, same pages: what has a video, and the new questions whose video the student generates. */
const LISTS = {
  library: { name: "Library", about: "Videos that are ready to watch.", has: (q: Question) => !!q.video },
  "new-learning": { name: "New learning", about: "Answer first, then generate the video.", has: (q: Question) => q.set === "new-learning" },
};
type ListId = keyof typeof LISTS;
const LIST_IDS = (Object.keys(LISTS) as ListId[]).filter((l) => l === "library" || !LIBRARY_ONLY);
const isList = (s: string): s is ListId => (LIST_IDS as string[]).includes(s);
/** What the library opens with: its Recent button. Any other filter, All included, leaves it. */
const NEWEST = ["chemistry_Adv26_q3", "maths_Main3", "physics_Adv7"];
const HINDI = ["chemistry_Main12", "physics_Main7"]; // Hindi narration
const RECENT = [...NEWEST, "maths_Adv1", ...HINDI];
const FILTERS = ["subject", "exam", "difficulty", "show"];
const cap = (s: string) => s[0].toUpperCase() + s.slice(1);

/** Hash routes: #/ , #/<list> , #/<list>/<question id>, where <list> is library or new-learning. The filters
 * (?subject=&exam=&difficulty=, or show=all; none of them in the library means Recent) ride along for Prev/Next. */
function useRoute() {
  const read = () => {
    const [path, query = ""] = location.hash.slice(1).split("?");
    return { path: path || "/", params: new URLSearchParams(query) };
  };
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const on = () => { setRoute(read()); window.scrollTo(0, 0); };
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  return route;
}

const go = (path: string, params?: URLSearchParams) => {
  const q = params?.toString();
  location.hash = q ? `${path}?${q}` : path;
};

export default function App() {
  const [questions, setQuestions] = useState<Question[] | null>(null);
  const [error, setError] = useState("");
  const { path, params } = useRoute();
  const load = () => fetch("data.json").then((r) => r.json()).then(setQuestions).catch((e) => setError(String(e)));
  useEffect(() => { load(); }, []);

  const subject = params.get("subject") ?? "all";
  const exam = params.get("exam") ?? "all";
  const difficulty = params.get("difficulty") ?? "all";
  const [, first = "", id] = path.split("/");
  const list: ListId = isList(first) ? first : "library";
  const all = useMemo(() => (questions ?? []).filter(LISTS[list].has), [questions, list]);
  const recent = list === "library" && !FILTERS.some((k) => params.has(k));
  const shown = useMemo(
    () => recent ? RECENT.flatMap((id) => all.find((q) => q.id === id) ?? []) : all.filter((q) => (subject === "all" || q.subject === subject) && (exam === "all" || q.exam === exam)
      && (difficulty === "all" || q.difficulty === difficulty)),
    [all, recent, subject, exam, difficulty],
  );

  let page;
  if (error) page = <p className="note">Could not load the paper. {LIBRARY_ONLY ? "Please refresh the page." : <>{error}. Run <code>npm run dev</code> in web/.</>}</p>;
  else if (!questions) page = <p className="note">Loading the paper…</p>;
  else if (isList(first) && id) {
    const i = shown.findIndex((q) => q.id === id);
    const q = shown[i] ?? questions.find((x) => x.id === id);
    page = q ? <QuestionPage key={`${list}/${q.id}`} q={q} list={list} prev={shown[i - 1]} next={i < 0 ? undefined : shown[i + 1]}
                             params={params} onMade={load} />
             : <p className="note">No such question.</p>;
  } else if (isList(first)) page = <Paper list={list} shown={shown} all={all} recent={recent} subject={subject} exam={exam} difficulty={difficulty} params={params} />;
  else page = <Home questions={questions} />;

  return <main className="app">{page}</main>;
}

function Title({ small }: { small?: boolean }) {
  return (
    <h1 className={small ? "title small" : "title"} onClick={() => go("/")}>
      JEE<span className="qmark">?</span>PAPER
    </h1>
  );
}

function Home({ questions }: { questions: Question[] }) {
  return (
    <section className="home">
      <Title />
      <div className="card hero">
        <h2>Study the JEE paper</h2>
        <p>Real 2026 questions. Try each one first, then watch how it is solved.</p>
      </div>
      <div className="doors">
        {LIST_IDS.map((l) => (
          <button key={l} className="card door" onClick={() => go(`/${l}`)}>
            <b>{LISTS[l].name} →</b>
            <span>{LISTS[l].about}</span>
            <span className="muted small">{questions.filter(LISTS[l].has).length} questions</span>
          </button>
        ))}
      </div>
    </section>
  );
}

function Chips<T extends string>({ values, value, onPick }: { values: readonly T[]; value: string; onPick: (v: T) => void }) {
  return (
    <div className="chips" role="group">
      {values.map((v) => (
        <button key={v} className={v === value ? "chip on" : "chip"} aria-pressed={v === value} onClick={() => onPick(v)}>
          {cap(v)}
        </button>
      ))}
    </div>
  );
}

/** Library | New learning, on every list page. */
function Tabs({ list }: { list: ListId }) {
  if (LIST_IDS.length < 2) return null;
  return (
    <nav className="tabs">
      {LIST_IDS.map((l) => (
        <a key={l} href={`#/${l}`} className={l === list ? "tab on" : "tab"} aria-current={l === list ? "page" : undefined}>{LISTS[l].name}</a>
      ))}
    </nav>
  );
}

function Level({ q }: { q: Question }) {
  return <span className={`tag level ${q.difficulty}`}>{cap(q.difficulty)}</span>;
}

function Paper({ list, shown, all, recent, subject, exam, difficulty, params }: {
  list: ListId; shown: Question[]; all: Question[]; recent: boolean; subject: string; exam: string; difficulty: string; params: URLSearchParams;
}) {
  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params);
    if (v === "all") p.delete(k); else p.set(k, v);
    if (list === "library") p.set("show", "all");
    go(`/${list}`, p);
  };
  return (
    <section>
      <Title small />
      <Tabs list={list} />
      <div className="filters">
        {list === "library" && (
          <button className={recent ? "chip recent on" : "chip recent"} aria-pressed={recent} onClick={() => go("/library")}>★ Recent</button>
        )}
        <Chips values={SUBJECTS} value={recent ? "" : subject} onPick={(v) => set("subject", v)} />
        <Chips values={EXAMS} value={recent ? "" : exam} onPick={(v) => set("exam", v)} />
        <Chips values={LEVELS} value={recent ? "" : difficulty} onPick={(v) => set("difficulty", v)} />
      </div>
      <p className="muted count">{LISTS[list].about} {shown.length} of {all.length} questions.</p>
      <div className="grid">
        {shown.map((q) => (
          <button key={q.id} className={`card tile ${q.difficulty}`} onClick={() => go(`/${list}/${q.id}`, params)}>
            <span className="tags">
              <Level q={q} />
              <span className={`tag ${q.subject}`}>{cap(q.subject)}</span>
              <span className="tag">{q.exam === "main" ? "Main" : "Advanced"}</span>
              {q.video && <span className="tag has-video">▶ video</span>}
              {NEWEST.includes(q.id) && <span className="tag newest">New</span>}
              {HINDI.includes(q.id) && <span className="tag hindi" title="Hindi narration">HN</span>}
            </span>
            <span className="tile-text">{q.text.length > 140 ? q.text.slice(0, 140) + "…" : q.text}</span>
            <span className="muted small">{q.paper} · Q{q.question_number}</span>
          </button>
        ))}
      </div>
    </section>
  );
}

type Stage = "ask" | "passed" | "right" | "wrong";

function QuestionPage({ q: saved, list, prev, next, params, onMade }: {
  q: Question; list: ListId; prev?: Question; next?: Question; params: URLSearchParams; onMade: () => void;
}) {
  const [stage, setStage] = useState<Stage>("ask");
  const [picked, setPicked] = useState("");
  const [learn, setLearn] = useState(false);
  const [made, setMade] = useState<Pick<Question, "video" | "captions">>({});  // a video generated on this page
  const [demo, setDemo] = useState(false);
  const q = { ...saved, ...made };
  const numeric = q.options.length === 0;
  const done = stage === "passed" || stage === "right" || stage === "wrong";

  const submit = () => {
    const ok = numeric
      ? Math.abs(Number(picked) - (q.answer.value ?? NaN)) <= Math.max(q.answer.tolerance ?? 0, 1e-9) * Math.max(1, Math.abs(q.answer.value ?? 0))
      : picked === q.answer.label;
    setStage(ok ? "right" : "wrong");
  };
  const optionClass = (label: string) => {
    if (!done) return label === picked ? "pill opt picked" : "pill opt";
    if (label === q.answer.label) return "pill opt right";
    return label === picked ? "pill opt wrong" : "pill opt faded";
  };
  const correct = numeric ? String(q.answer.value) : `${q.answer.label}) ${q.options.find((o) => o.label === q.answer.label)?.text ?? ""}`;
  const startLearning = () => { if (stage === "ask") setStage("passed"); setLearn(true); window.scrollTo(0, 0); };
  const verdict = stage === "right" ? `You chose ${picked} ✓` : stage === "wrong" ? `You chose ${picked} ✗` : "You passed";

  if (learn && q.video) {
    return (
      <section className="learn">
        <div className="topbar">
          <button className="pill back" onClick={() => setLearn(false)}>← Back to question</button>
          <Title small />
          <span className="muted small">{cap(q.subject)} · {q.exam === "main" ? "Main" : "Advanced"}</span>
        </div>
        <div className="learn-split">
          <aside className={`card mini ${q.difficulty}`}>
            <p className="muted small"><Level q={q} /> {q.paper} · Q{q.question_number}</p>
            <Topics q={q} />
            <p className="qtext">{q.text}</p>
            {q.figure && <img className="figure" src={q.figure} alt="Figure for this question" />}
            {!numeric && (
              <div className="mini-options">
                {q.options.map((o) => <span key={o.label} className={optionClass(o.label)}>{o.label}) {o.text}</span>)}
              </div>
            )}
            <p className={`verdict ${stage}`}>{verdict}<br />Correct: <b>{correct}</b></p>
          </aside>
          <video className="video" controls autoPlay playsInline preload="metadata" src={q.video}>
            {q.captions && <track kind="captions" src={q.captions} srcLang={HINDI.includes(q.id) ? "hi" : "en"} label={HINDI.includes(q.id) ? "Hindi" : "English"} default />}
          </video>
        </div>
      </section>
    );
  }

  return (
    <section>
      <div className="topbar">
        <button className="pill back" onClick={() => go(`/${list}`, params)}>← {LISTS[list].name}</button>
        <Title small />
        <span className="muted small">{cap(q.subject)} · {q.exam === "main" ? "Main" : "Advanced"}</span>
      </div>

      <div className="split">
        <div className={`card question ${q.difficulty}`}>
          <p className="muted small"><Level q={q} /> {q.paper} · Q{q.question_number}</p>
          <Topics q={q} />
          <p className="qtext">{q.text}</p>
          {q.figure && <img className="figure" src={q.figure} alt="Figure for this question" />}
        </div>

        <div className="side">
          {numeric ? (
            <div className="numeric">
              <input
                className="pill input" inputMode="decimal" placeholder="Your answer (a number)" value={picked}
                disabled={done} onChange={(e) => setPicked(e.target.value)}
              />
            </div>
          ) : (
            <div className="options">
              {q.options.map((o) => (
                <button key={o.label} className={optionClass(o.label)} disabled={done} onClick={() => setPicked(o.label)}>
                  {o.label}) {o.text}
                </button>
              ))}
            </div>
          )}

          {stage === "ask" && (
            <div className="actions">
              <button className="pill action" disabled={!picked} onClick={submit}>Answer</button>
              <button className="pill action ghost" onClick={() => setStage("passed")}>Pass</button>
            </div>
          )}
          {stage === "ask" && q.video && (
            <button className="pill learn-btn" onClick={startLearning}>▶ Learn with video</button>
          )}
          {stage === "ask" && <p className="muted small hint">{picked ? "Lock it in with Answer." : "Pick an option, or Pass to see the solution."}</p>}

          {done && (
            <div className={`card result ${stage}`}>
              <h3>
                {stage === "right" && "Correct! Cross check your method with the video."}
                {stage === "wrong" && "Not quite. Let's understand it with the video."}
                {stage === "passed" && "Let's understand it with the video explanation."}
              </h3>
              {stage !== "right" && <p>Correct answer: <b>{correct}</b></p>}
              {q.video ? (
                <>
                  <button className="pill learn-btn" onClick={startLearning}>▶ Learn with video</button>
                  {demo && <p className="muted small demo-note">Demo video: placeholder text, not the real solution.</p>}
                </>
              ) : !LIBRARY_ONLY && (
                <Generate id={q.id} onReady={(job) => { setMade({ video: job.video, captions: job.captions }); setDemo(job.demo); if (!job.demo) onMade(); }} />
              )}
            </div>
          )}
        </div>
      </div>

      <nav className="prevnext">
        <button className="pill" disabled={!prev} onClick={() => prev && go(`/${list}/${prev.id}`, params)}>← Prev</button>
        <button className="pill" disabled={!next} onClick={() => next && go(`/${list}/${next.id}`, params)}>Next →</button>
      </nav>
    </section>
  );
}

type Job = {
  status: "none" | "queued" | "running" | "done" | "failed";
  stage: string | null;
  stages: string[];
  demo: boolean;
  error: string | null;
  blocked: string | null;
  about_inr: number | null;
  video?: string;
  captions?: string;
};

const STAGE_NAMES: Record<string, string> = {
  solve: "Solving the question", script: "Writing the script", plan: "Planning the scenes", render: "Voice and animation",
};

/** The Generate video button and its progress. The server (cli serve) runs solve, script, scene plan and render. */
function Generate({ id, onReady }: { id: string; onReady: (job: Job) => void }) {
  const [job, setJob] = useState<Job | null>(null);
  const [offline, setOffline] = useState(false);
  const [problem, setProblem] = useState("");
  const [pressed, setPressed] = useState(false);
  const busy = job?.status === "queued" || job?.status === "running";

  const call = async (method: "GET" | "POST") => {
    try {
      const r = await fetch(`/api/videos/${id}`, { method, headers: { "X-Requested-With": "jee-paper" } });
      const body = await r.json();  // not JSON: nothing behind /api
      setOffline(false);
      if (r.ok) { setJob(body); setProblem(""); if (body.status === "done") onReady(body); }
      else setProblem(body.detail ?? `Error ${r.status}`);
    } catch { setOffline(true); }
  };
  useEffect(() => { call("GET"); }, [id]);
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(() => call("GET"), 2000);
    return () => clearInterval(t);
  }, [busy, id]);

  if (offline) {
    return (
      <div className="generate">
        <button className="pill learn-btn" onClick={() => call("GET")}>{busy ? "Reconnect" : "Try again"}</button>
        <p className="muted small">The video server is not running. Start it in backend/ with <code>python -m jee_explainer.cli serve</code>.</p>
      </div>
    );
  }
  if (!job) return <p className="muted small" role="status">{problem || "Checking the video server…"}</p>;
  if (busy) {
    const at = job.stages.indexOf(job.stage ?? "");
    return (
      <div className="generate" role="status">
        <p><b>{job.status === "queued" ? "Waiting for another video to finish…" : "Making your video. You can stay on this page."}</b></p>
        <ol className="progress">
          {job.stages.map((s, i) => (
            <li key={s} className={i < at ? "done" : i === at ? "now" : ""}>{STAGE_NAMES[s] ?? s}{i < at && " ✓"}</li>
          ))}
        </ol>
      </div>
    );
  }
  const error = problem || job.error;
  const start = async () => { setPressed(true); await call("POST"); setPressed(false); };
  return (
    <div className="generate">
      {error && <p className="error small" role="alert">{error}</p>}
      <button className="pill learn-btn" disabled={pressed || !!job.blocked} onClick={start}>
        ✨ {error ? "Try again" : "Generate video"}
      </button>
      <p className="muted small">
        {job.blocked ?? (job.demo ? "Demo mode: fake AI answers, no cost." : `Takes about 10 minutes${job.about_inr ? ` and about ₹${job.about_inr}` : ""}.`)}
      </p>
    </div>
  );
}

/** Chapter first (bold), then the concepts, as highlighted chips. */
function Topics({ q }: { q: Question }) {
  if (!q.topics?.length) return null;
  return <p className="topics">{q.topics.map((t, i) => <span key={t} className={i ? "topic" : "topic main"}>{t}</span>)}</p>;
}
