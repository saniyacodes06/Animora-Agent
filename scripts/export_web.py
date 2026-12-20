"""Build web/public/data.json and web/public/media/ for the quiz site from data/questions and outputs/.

Each question gets its figure and, if one exists, a video: the newest outputs/<id>/*/video.mp4, unless
PICK names a version. Subtitles (video.srt) are converted to WebVTT so the browser can show them.
Run from anywhere: python scripts/export_web.py

    python scripts/export_web.py --publish https://storage.googleapis.com/<bucket>

also writes web/site/ (committed): the questions with a video, their figures and captions, and video links into
that bucket. The public site is built from it, and a computer without the mp4 files plays the bucket's videos.
"""
import argparse
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "web" / "public"
SITE = ROOT / "web" / "site"
PICK: dict[str, str] = {}  # question id: start of the outputs/ folder name to show instead of the newest


def video_dir(qid: str) -> Path | None:
    """Hand-archived vN_ folders and make's <date>_<run> folders alike: the newest video wins."""
    dirs = sorted((d for d in (ROOT / "outputs" / qid).glob("*/") if (d / "video.mp4").is_file()),
                  key=lambda d: (d / "video.mp4").stat().st_mtime)
    picked = [d for d in dirs if d.name.startswith(PICK.get(qid, "\0"))]
    return (picked or dirs or [None])[-1]


def copy(src: Path, dst: Path) -> None:
    if not dst.is_file() or dst.stat().st_size != src.stat().st_size or dst.stat().st_mtime < src.stat().st_mtime:
        shutil.copy2(src, dst)


def publish(rows: list[dict], bucket_url: str, published: dict[str, dict]) -> None:
    """web/site/ from the rows whose video file is here. A changed video gets a new name in the bucket, so the live
    site keeps playing the old one, with its own captions, until this is deployed. Prints what to upload."""
    shutil.rmtree(SITE, ignore_errors=True)
    (SITE / "media").mkdir(parents=True)
    out = []
    for r in rows:
        if not r.get("video", "").startswith("media/"):
            continue
        for k in ("figure", "captions"):
            if k in r:
                shutil.copy2(PUBLIC / r[k], SITE / r[k])
        old = published.get(r["id"], {})
        url = old.get("video", "")
        if old.get("video_version") != r["video_version"] or not url.startswith(bucket_url):
            url = f"{bucket_url.rstrip('/')}/{r['id']}-{r['video_version']}.mp4"
            print(f"upload: web/public/{r['video']} {url.replace('https://storage.googleapis.com/', 'gs://')}")
        out.append({**r, "video": url})
    (SITE / "data.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"web/site: {len(out)} questions with a video")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--publish", metavar="BUCKET_URL")
    bucket_url = ap.parse_args().publish
    if bucket_url and not bucket_url.startswith("https://"):
        ap.error("--publish needs the bucket's https:// address")
    data = SITE / "data.json"
    published = {r["id"]: r for r in json.loads(data.read_text(encoding="utf-8"))} if data.is_file() else {}
    media = PUBLIC / "media"
    media.mkdir(parents=True, exist_ok=True)
    out = []
    # data/inbox holds new questions: only the question, answer, difficulty and topics, no solution and no video yet
    files = {f.stem: f for folder in ("inbox", "questions") for f in (ROOT / "data" / folder).glob("*.json")}
    for _, f in sorted(files.items()):
        q = json.loads(f.read_text(encoding="utf-8"))
        if "id" not in q:  # final.json is a list file, not a question
            continue
        row = {k: q[k] for k in ("id", "paper", "question_number", "subject", "exam", "difficulty", "text",
                                 "answer")}
        row["options"], row["topics"] = q.get("options") or [], q.get("topics") or []
        if q.get("set"):
            row["set"] = q["set"]  # "new-learning": listed on that page, video or not
        fig = (q.get("figure") or {}).get("path")
        if fig and (ROOT / fig).is_file():
            copy(ROOT / fig, media / f"{q['id']}{Path(fig).suffix}")
            row["figure"] = f"media/{q['id']}{Path(fig).suffix}"
        vd = video_dir(q["id"])
        if vd:
            copy(vd / "video.mp4", media / f"{q['id']}.mp4")
            row["video"] = f"media/{q['id']}.mp4"
            row["video_version"] = vd.name
            if (vd / "video.srt").is_file():
                srt = (vd / "video.srt").read_text(encoding="utf-8")
                vtt = "WEBVTT\n\n" + re.sub(r"(\d\d:\d\d:\d\d),(\d\d\d)", r"\1.\2", srt)
                (media / f"{q['id']}.vtt").write_text(vtt, encoding="utf-8")
                row["captions"] = f"media/{q['id']}.vtt"
        elif q["id"] in published:  # made on another computer: play it from the bucket
            there = published[q["id"]]
            row |= {k: there[k] for k in ("video", "video_version", "captions") if k in there}
            if "captions" in row:
                copy(SITE / row["captions"], PUBLIC / row["captions"])
        out.append(row)
    (PUBLIC / "data.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(out)} questions, {sum('video' in r for r in out)} with video")
    if bucket_url:
        here = sum(r.get("video", "").startswith("media/") for r in out)
        if here < len(published):  # would drop videos from the public site
            raise SystemExit(f"only {here} video files here, {len(published)} are published: run it where they all are")
        publish(out, bucket_url, published)


if __name__ == "__main__":
    main()
