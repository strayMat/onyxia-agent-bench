"""Page HTML autonome pour explorer un run Harbor (jobs + definitions de taches).

    python harbor/report_html.py jobs/ harbor_tasks/ -o harbor_report.html

Matrice taches x jobs (nop / oracle x config) avec alertes, puis pour chaque job et essai :
reward, timing, checks du verifier, fichiers (logs, grade_report, config). Les taches
exportees (instruction, Dockerfile, couches, grader, solution) sont incluses ; le paquet
`tests/bench/` (identique partout), les lock.json et les fichiers binaires ou > 200 Ko sont omis.
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path

HERE = Path(__file__).parent
MAX_BYTES = 200_000


def text(p: Path):
    b = p.read_bytes()
    if len(b) > MAX_BYTES:
        return f"(fichier omis : {len(b)} octets)"
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return f"(fichier binaire omis : {len(b)} octets)"


def load_json(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def jobs_data(root: Path):
    jobs = []
    for jd in sorted(p for p in root.iterdir() if (p / "result.json").is_file()):
        r = load_json(jd / "result.json")
        name, stats = next(iter(r["stats"]["evals"].items()), ("?__?", {}))
        agent, _, source = name.partition("__")
        trials = []
        for td in sorted(p for p in jd.iterdir() if (p / "result.json").is_file()):
            tr = load_json(td / "result.json")
            files = {str(f.relative_to(td)): text(f) for f in sorted(td.rglob("*"))
                     if f.is_file() and f.name != "lock.json"}
            trials.append(dict(
                name=td.name, task=tr["task_name"],
                reward=(tr.get("verifier_result") or {}).get("rewards"),
                exception=tr.get("exception_info"), agent=tr.get("agent_info") or {},
                t=dict(start=tr.get("started_at"), end=tr.get("finished_at"),
                       env=tr.get("environment_setup"), agent=tr.get("agent_execution"),
                       ver=tr.get("verifier")),
                files=files))
        jobs.append(dict(
            name=jd.name, agent=agent, source=source,
            metrics=(stats.get("metrics") or [{}])[0], n=r.get("n_total_trials"),
            errors=stats.get("n_errors", 0), start=r.get("started_at"), end=r.get("finished_at"),
            log=text(jd / "job.log") if (jd / "job.log").is_file() else None,
            config=load_json(jd / "config.json"), trials=trials))
    return jobs


def tasks_data(root: Path):
    blobs, tasks = {}, []
    if not root or not root.is_dir():
        return dict(tasks=tasks, blobs=blobs)
    for cfg in sorted(p for p in root.iterdir() if p.is_dir()):
        for td in sorted(p for p in cfg.iterdir() if p.is_dir()):
            files, nb = {}, 0
            for d, _, names in os.walk(td):
                for n in names:
                    f = Path(d) / n
                    if "tests/bench" in f.as_posix():
                        nb += 1
                        continue
                    s = text(f)
                    h = hashlib.md5(s.encode()).hexdigest()[:12]
                    blobs[h] = s
                    files[str(f.relative_to(td))] = h
            tasks.append(dict(config=cfg.name, task=td.name, files=dict(sorted(files.items())),
                              bench_files=nb))
    return dict(tasks=tasks, blobs=blobs)


def embed(obj) -> str:
    return json.dumps(obj).replace("</", "<\\/")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("jobs", type=Path)
    ap.add_argument("tasks", type=Path, nargs="?")
    ap.add_argument("-o", "--out", type=Path, default=Path("harbor_report.html"))
    ap.add_argument("--note", default="", help="texte ajoute au pied de page (ex. lien du run CI)")
    a = ap.parse_args()
    today = datetime.date.today().isoformat()
    footer = (f"Generated on {today} by <code>harbor/report_html.py</code> from <code>{a.jobs.name}/</code>"
              + (f" and <code>{a.tasks.name}/</code>" if a.tasks else "")
              + ". Agents <code>nop</code> and <code>oracle</code> call no model. Lock files, "
                "binary files and the shared <code>tests/bench/</code> package are left out. "
              + a.note)
    page = ((HERE / "report_template.html").read_text()
            .replace("__FOOTER__", footer)
            .replace("__DATA__", embed(jobs_data(a.jobs)))
            .replace("__TASKS__", embed(tasks_data(a.tasks))))
    a.out.write_text(page)
    print(f"{a.out} ({len(page) // 1024} Ko)")


if __name__ == "__main__":
    main()
