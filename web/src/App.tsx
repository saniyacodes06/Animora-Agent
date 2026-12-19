import { useEffect, useMemo, useState } from "react";

type Question = {
  id: string;
  paper: string;
  question_number: string;
  topics: string[];
  subject: "physics" | "chemistry" | "maths";
  exam: "main" | "advanced";
  difficulty: string;
  text: string;
  options: { label: string; text: string }[];
  answer: { label: string | null; value: number | null; tolerance?: number };
  steps: string[];
  figure?: string;
  video?: string;
  captions?: string;
};

const SUBJECTS = ["all", "physics", "chemistry", "maths"] as const;
const EXAMS = ["all", "main", "advanced"] as const;
const cap = (s: string) => s[0].toUpperCase() + s.slice(1);

/** Hash routes: #/ , #/paper?subject=&exam= , #/q/<id>?subject=&exam= (the filter rides along for Prev/Next). */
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
  useEffect(() => {
    fetch("data.json").then((r) => r.json()).then(setQuestions).catch((e) => setError(String(e)));
  }, []);

  const subject = params.get("subject") ?? "all";
  const exam = params.get("exam") ?? "all";
  const shown = useMemo(
    () => (questions ?? []).filter((q) => (subject === "all" || q.subject === subject) && (exam === "all" || q.exam === exam)),
    [questions, subject, exam],
  );

  let page;
  if (error) page = <p className="note">Could not load the paper: {error}. Run <code>npm run dev</code> in web/.</p>;
  else if (!questions) page = <p className="note">Loading the paper…</p>;
  else if (path.startsWith("/q/")) {
    const i = shown.findIndex((q) => q.id === path.slice(3));
    const q = shown[i] ?? questions.find((x) => x.id === path.slice(3));
    page = q ? <QuestionPage key={q.id} q={q} prev={shown[i - 1]} next={shown[i + 1]} params={params} />
             : <p className="note">No such question.</p>;
  } else if (path === "/paper") page = <Paper shown={shown} all={questions} subject={subject} exam={exam} params={params} />;
  else page = <Home count={questions.length} videos={questions.filter((q) => q.video).length} />;

  return <main className="app">{page}</main>;
}

function Title({ small }: { small?: boolean }) {
  return (
    <h1 className={small ? "title small" : "title"} onClick={() => go("/")}>
      JEE<span className="qmark">?</span>PAPER
    </h1>
  );
}

function Home({ count, videos }: { count: number; videos: number }) {
  return (
    <section className="home">
      <Title />
      <div className="card hero">
        <h2>Study the JEE paper</h2>
        <p>Real 2026 questions. Try each one first, then watch how it is solved.</p>
        <p className="muted">{count} questions · {videos} with video explanations</p>
      </div>
      <button className="pill big" onClick={() => go("/paper")}>See paper →</button>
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

function Paper({ shown, all, subject, exam, params }: {
  shown: Question[]; all: Question[]; subject: string; exam: string; params: URLSearchParams;
}) {
  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params);
    if (v === "all") p.delete(k); else p.set(k, v);
    go("/paper", p);
  };
  return (
    <section>
      <Title small />
      <div className="filters">
        <Chips values={SUBJECTS} value={subject} onPick={(v) => set("subject", v)} />
        <Chips values={EXAMS} value={exam} onPick={(v) => set("exam", v)} />
      </div>
      <p className="muted count">{shown.length} of {all.length} questions</p>
      <div className="grid">
        {shown.map((q) => (
          <button key={q.id} className="card tile" onClick={() => go(`/q/${q.id}`, params)}>
            <span className="tags">
              <span className={`tag ${q.subject}`}>{cap(q.subject)}</span>
              <span className="tag">{q.exam === "main" ? "Main" : "Advanced"}</span>
              {q.video && <span className="tag has-video">▶ video</span>}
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

function QuestionPage({ q, prev, next, params }: { q: Question; prev?: Question; next?: Question; params: URLSearchParams }) {
  const [stage, setStage] = useState<Stage>("ask");
  const [picked, setPicked] = useState("");
  const [learn, setLearn] = useState(false);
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
          <button className="link" onClick={() => setLearn(false)}>← Back to question</button>
          <Title small />
          <span className="muted small">{cap(q.subject)} · {q.exam === "main" ? "Main" : "Advanced"}</span>
        </div>
        <div className="learn-split">
          <aside className="card mini">
            <p className="muted small">{q.paper} · Q{q.question_number}</p>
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
            {q.captions && <track kind="captions" src={q.captions} srcLang="en" label="English" default />}
          </video>
        </div>
      </section>
    );
  }

  return (
    <section>
      <div className="topbar">
        <button className="link" onClick={() => go("/paper", params)}>← Paper</button>
        <Title small />
        <span className="muted small">{cap(q.subject)} · {q.exam === "main" ? "Main" : "Advanced"}</span>
      </div>

      <div className="split">
        <div className="card question">
          <p className="muted small">{q.paper} · Q{q.question_number}</p>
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
                {stage === "right" && "Correct! Cross check: is this how you solved it?"}
                {stage === "wrong" && "Not quite. Let's understand it with the video."}
                {stage === "passed" && "Let's understand it with the video explanation."}
              </h3>
              {stage !== "right" && <p>Correct answer: <b>{correct}</b></p>}
              {q.video ? (
                <button className="pill learn-btn" onClick={startLearning}>▶ Learn with video</button>
              ) : (
                <div className="steps">
                  <p className="muted">Video coming soon. The solution in steps:</p>
                  <ol>{q.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      <nav className="prevnext">
        <button className="pill" disabled={!prev} onClick={() => prev && go(`/q/${prev.id}`, params)}>← Prev</button>
        <button className="pill" disabled={!next} onClick={() => next && go(`/q/${next.id}`, params)}>Next →</button>
      </nav>
    </section>
  );
}

/** Chapter first (bold), then the concepts, as highlighted chips. */
function Topics({ q }: { q: Question }) {
  if (!q.topics?.length) return null;
  return <p className="topics">{q.topics.map((t, i) => <span key={t} className={i ? "topic" : "topic main"}>{t}</span>)}</p>;
}
