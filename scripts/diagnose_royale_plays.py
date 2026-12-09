"""Why recorded CR-Bot plays went wrong (royale.action_diagnosis), over Live session folders. Read only.

  python scripts/diagnose_royale_plays.py [SESSIONS_DIR] [--json OUT]
SESSIONS_DIR defaults to ~/.CoC_Bot/royale_sessions. Needs the local Clash-AI runtime (CLASH_AI_ROOT, default
C:/AI/clash-ai) for CR-Bot's deploy masks; without it only the coordinate and confirmation checks run.
"""
import argparse, json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from royale.action_diagnosis import crbot_deploy_mask, diagnose, summary   # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("sessions", nargs="?", default=str(Path.home() / ".CoC_Bot/royale_sessions"))
    parser.add_argument("--json")
    parser.add_argument("--model", default="CR-Bot", help="only sessions whose session.json model starts with this")
    args = parser.parse_args()
    clash_ai = Path(os.environ.get("CLASH_AI_ROOT", "C:/AI/clash-ai"))
    mask = None
    if (clash_ai / "clashai/neural_telemetry.py").is_file():
        sys.path.insert(0, str(clash_ai))
        mask = crbot_deploy_mask()
    plays, per_session = [], {}
    for folder in sorted(Path(args.sessions).iterdir()):
        meta = folder / "session.json"
        model = json.loads(meta.read_text(encoding="utf-8")).get("model", "") if meta.is_file() else ""
        # A model's "tile" is in its own space (Native answers on its 20:9 picture): diagnose one model at a time.
        if not model.startswith(args.model):
            continue
        if (folder / "plays.jsonl").is_file() and (folder / "events.jsonl").is_file():
            found = diagnose(folder, mask)
            if found:
                per_session[folder.name] = summary(found)
                plays.extend(found)
    report = {"legality_checked": mask is not None, "all": summary(plays), "sessions": per_session}
    text = json.dumps(report, indent=1, default=str)
    if args.json:
        Path(args.json).write_text(text, encoding="utf-8")
    print(json.dumps(report["all"], indent=1, default=str))


if __name__ == "__main__":
    main()
