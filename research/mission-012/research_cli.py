"""Mission 020: unified offline research interface. Reuses the published experiment scripts; adds no model, no download.

  python -B research/mission-012/research_cli.py run    [--out DIR] [--yogurt DIR]   # re-run everything, then build the view
  python -B research/mission-012/research_cli.py view   [--results DIR] [--out DIR]  # build the view from existing JSON
  python -B research/mission-012/research_cli.py show   [--section NAME]             # print the last view (terminal)

Every displayed number carries: the experiment script (+ its current SHA-256), the result file (+ SHA-256), the model
checksum it was measured on, the environment recorded by that run, and a status:
  MEASURED  - produced by the named experiment and the model checksum it recorded matches the file now.
              This does NOT verify the script, data or dependencies at execution time: each item lists
              provenance.verified and provenance.unverified explicitly.
  STALE     - produced, but a referenced model/script changed since (re-run needed)
  MISSING   - the experiment could run here but has no result yet
  BLOCKED   - cannot be run in this environment / without an external decision (reason given)
Output: <out>/research_view.json and <out>/research_view.md
"""
import argparse, hashlib, json, os, platform, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent            # research/mission-012
ROOT = HERE.parents[1]
SCRIPTS, RESULTS = HERE / "scripts", HERE / "results"
CLOUD_DET = Path.home() / ".CoC_Bot/models/cr_detector_v8.onnx"


def sha(p):
    p = Path(p)
    if not p.is_file(): return None
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def load(d, *names):
    for n in names:
        p = Path(d) / n
        if p.is_file(): return json.loads(p.read_text(encoding="utf-8")), p
    return None, None


def item(name, status, value=None, *, script=None, result=None, model=None, env=None, note=None, reason=None, evidence="functional"):
    """evidence: functional | quality_measured | author_reported | none - functional success is never model quality."""
    e = {"name": name, "status": status, "evidence_class": evidence if status in ("MEASURED", "STALE") or evidence == "author_reported" else "none"}
    if value is not None: e["value"] = value
    if script:
        rec = (env or {}).get("script_sha256") if isinstance(env, dict) else None
        e["experiment"] = {"script": str(Path(script).relative_to(ROOT)), "script_sha256_current": sha(script),
                           "script_sha256_recorded_at_execution": rec or "NOT RECORDED (pre-M021 experiment)",
                           "script_unchanged_since_execution": (rec == sha(script)) if rec else "UNKNOWN"}
    if result: e["result_file"] = {"path": str(Path(result).relative_to(ROOT)) if str(result).startswith(str(ROOT)) else str(result), "sha256": sha(result)}
    if model is not None: e["model"] = model
    e["environment"] = env if env else "NOT RECORDED by this experiment"
    ver, unv = [], []
    m = model or {}
    for k, v in ([("model", m)] if "verified" in m else [(k, v) for k, v in m.items() if isinstance(v, dict) and "verified" in v]):
        (ver if v["verified"] else unv).append(f"{k} checksum")
    if script: (ver if e["experiment"]["script_unchanged_since_execution"] is True else unv).append("script at execution time")
    if status in ("MEASURED", "STALE"): unv += ["input data / dependency versions (only as recorded in environment)"]
    e["provenance"] = {"verified": ver, "unverified": unv}
    if note: e["note"] = note
    if reason: e["reason"] = reason
    return e


def model_check(path, recorded):
    """Compare the checksum the experiment recorded with the file as it is now. Identity only - never ownership."""
    cur = sha(path) if path else None
    m = {"path": str(path) if path else None, "sha256_recorded": recorded, "sha256_now": cur}
    m["verified"] = cur is not None and cur == recorded
    return m


def status_for(m, base="MEASURED"):
    return base if m["verified"] else ("STALE" if m["sha256_now"] else "BLOCKED")


def build(rd):
    V = {"generated_env": {"python": platform.python_version(), "platform": platform.platform()},
         "results_dir": str(rd), "sections": {}}
    S = V["sections"]

    # 1. model inventory + provenance -------------------------------------------------------------------------------
    sec = []
    m13, p13 = load(rd, "m013.json", "mission013_results.json")
    inv = json.loads((HERE / "manifests/model_inventory.json").read_text(encoding="utf-8")) if (HERE / "manifests/model_inventory.json").is_file() else {}
    if m13:
        for name, d in m13["models"].items():
            if not isinstance(d, dict) or "sha256" not in d: continue
            fn = name.split(" ")[0]
            cands = [ROOT / "assets/royale/models" / fn, ROOT / "assets/royale" / fn, ROOT / "assets/models" / fn, Path.home() / ".CoC_Bot/models" / fn]
            path = next((c for c in cands if c.is_file()), None)
            mc = model_check(path, d["sha256"])
            sec.append(item(f"model {name}", status_for(mc), {k: d.get(k) for k in ("status", "bytes", "inputs", "outputs") if k in d},
                            script=SCRIPTS / "mission013.py", result=p13, model=mc, env=m13.get("env"),
                            note="license/metadata as embedded in the file; provenance in manifests/model_inventory.json"))
    else:
        sec.append(item("model inventory", "MISSING", script=SCRIPTS / "mission013.py", reason="no m013 result"))
    sec.append(item("provenance manifest", "MEASURED" if inv else "MISSING", {"entries": len(inv) if isinstance(inv, (list, dict)) else 0},
                    result=HERE / "manifests/model_inventory.json" if inv else None, note="documentary evidence collected in M004/M007/M008"))
    sec.append(item("user fine-tuned detector (Windows PC)", "BLOCKED",
                    reason="file only on the user's PC; a SHA-256 different from the cloud copy shows only that the bytes differ - "
                           "it does NOT establish who trained it or on what data (needs the training run record)"))
    S["model_inventory"] = sec

    # 2. recorded-image evaluation ------------------------------------------------------------------------------------
    sec = []
    y, py = load(rd, "m013_yogurt.json", "mission013_yogurt_eval.json")
    if y:
        mc = model_check(y["model"]["path"] if Path(y["model"]["path"]).is_file() else CLOUD_DET, y["model"]["sha256"])
        sec.append(item("cloud cr_detector_v8 on Yogurt v2 test", status_for(mc),
                        {"mAP50_shared_classes_macro": y["mAP50_shared_classes_macro"], "recall@0.45_micro": y["recall@0.45_micro"],
                         "images": y["images_evaluated"], "gt_scored": y["gt_instances_scored"], "gt_unmapped": y["gt_instances_unmapped"]},
                        script=SCRIPTS / "mission013_yogurt_eval.py", result=py, model=mc, env=y.get("env"), evidence="quality_measured",
                        note="preliminary: training overlap with Yogurt unknown, labels incomplete, 44 shared classes only; "
                             "dataset annotations sha256 " + str(y.get("annotations_sha256"))[:16]))
    else:
        sec.append(item("cloud cr_detector_v8 on Yogurt v2 test", "MISSING", script=SCRIPTS / "mission013_yogurt_eval.py",
                        reason="run with --yogurt <extracted Yogurt v2 dir>"))
    sec.append(item("user fine-tuned detector on Yogurt v2 test", "BLOCKED", reason="model on the Windows PC; run_offline_eval.ps1 -Runtime -Yogurt"))
    S["recorded_image_eval"] = sec

    # 3. state representation -----------------------------------------------------------------------------------------
    st, pst = load(rd, "m020_state.json", "mission020_state.json")
    S["state_representation"] = [item("policy/board input-encoding invariants", "MEASURED" if st and st["summary"]["passed"] == st["summary"]["checks"] else ("MISSING" if not st else "MEASURED"),
                                       st["summary"] if st else None, script=SCRIPTS / "mission020_state.py", result=pst,
                                       model={"policy_json_sha256_recorded": st["env"]["policy_json_sha256"], "sha256_now": sha(ROOT / "assets/royale/policy.json")} if st else None,
                                       env=st.get("env") if st else None, note="synthetic moments; encoding correctness only, not decision quality")]

    # 4. policy / board functional ------------------------------------------------------------------------------------
    sec = []
    m6, p6 = load(rd, "m006.json", "mission006_results.json")
    if m6:
        for k, d in m6["experiments"].items():
            if not k.startswith("E2"): continue
            mc = model_check(ROOT / d["model"], d["sha256"]) if "sha256" in d and "model" in d else None
            if d["status"] == "NOT RUN":
                sec.append(item(k, "BLOCKED", {"author_published": d.get("published_test")}, script=SCRIPTS / "mission006_experiments.py", result=p6,
                                env=m6.get("env"), evidence="author_reported", reason="published accuracy is a moment-level split (leakage); policy trained on all 52 IL_Replay parts - "
                                                          "no unseen games (M018). Shown as author-reported, NOT measured by us"))
            else:
                sec.append(item(k, status_for(mc) if mc else "MEASURED", {x: v for x, v in d.items() if x not in ("model", "sha256")},
                                script=SCRIPTS / "mission006_experiments.py", result=p6, model=mc, env=m6.get("env"),
                                note="functional validity (shapes, probabilities, determinism); not decision quality"))
    else:
        sec.append(item("policy/board functional", "MISSING", script=SCRIPTS / "mission006_experiments.py"))
    d21, p21 = load(rd, "m021_diag.json", "mission021_diag.json")
    if d21:
        mc21 = {"policy.onnx": model_check(ROOT / "assets/royale/policy.onnx", d21["env"]["policy_onnx_sha256"]),
                "board.onnx": model_check(ROOT / "assets/royale/board.onnx", d21["env"]["board_onnx_sha256"])}
        ok = all(v["verified"] for v in mc21.values())
        sec.append(item("policy/board/native diagnostics: consistency, determinism, failure handling (M021)", "MEASURED" if ok else "STALE",
                        dict(d21["summary"], observations={k: v.get("observed", v.get("outputs_nonfinite")) for k, v in d21["checks"].items() if v["pass"] is None}),
                        script=SCRIPTS / "mission021_diag.py", result=p21, model=mc21, env=d21["env"],
                        note="synthetic inputs; functional evidence only - model quality NOT established"))
    else:
        sec.append(item("policy/board/native diagnostics (M021)", "MISSING", script=SCRIPTS / "mission021_diag.py"))
    sec.append(item("training membership: policy.onnx", "BLOCKED", reason="default build uses all 52 IL_Replay parts; the actual CLI arguments were not recorded, "
                    "so membership is inferred from code defaults, not observed. No unseen games under that assumption"))
    sec.append(item("training membership: board.onnx", "BLOCKED", reason="UNCERTAIN: parts 000012-000049 and 000051 are unseen ONLY IF the build used its "
                    "defaults (not recorded in board.json). Independent evaluation would need that confirmed plus one authorized download"))
    S["policy_board"] = sec

    # 5. simulators ---------------------------------------------------------------------------------------------------
    sec = []
    m18, p18 = load(rd, "m018.json", "mission018_results.json")
    if m18:
        sim_mc = model_check(ROOT / "src/royale/sim.py", m18["env"]["BASE_sha256"])
        sec.append(item("Python sim BASE/A/A2: mutual kill, hit count, convergence", status_for(sim_mc),
                        {"mutual_kill": m18["mutual_kill"], "hit_count": m18["hit_count"],
                         "convergence_dt0.4_exact": {k: v["scenarios_exact"] for k, v in m18["convergence_summary"].items() if k.endswith("dt0.4")}},
                        script=SCRIPTS / "mission018.py", result=p18, model={"sim.py": sim_mc}, env=m18["env"]))
    else:
        sec.append(item("Python sim BASE/A/A2", "MISSING", script=SCRIPTS / "mission018.py"))
    m16, p16 = load(rd, "m016.json", "mission016_results.json")
    if m16:
        sec.append(item("Python sim termination on invalid dt", "MEASURED", m16["termination"], script=SCRIPTS / "mission016.py", result=p16, env=m16["env"],
                        note="BASE hangs on dt <= 0 (known, research variants guard it)"))
    n, pn = load(rd, "m019_native.json", "mission019_native.json")
    if n and n.get("status") == "MEASURED":
        builds = {b["file"]: b["sha256"] for b in n["engine_builds_present"]}
        loaded = os.path.basename(n.get("loaded_from") or "")
        mc = model_check(ROOT / "assets/royale/engine" / loaded, builds.get(loaded))
        mc["source_tree_sha256"] = n["engine_source_tree_sha256"]
        env = dict(n["env"], loaded_build=loaded)
        sec.append(item("native engine: selftest + determinism + repo tests", status_for(mc),
                        {"selftest": n["selftest"], "in_process": {k: v for k, v in n["determinism_in_process"].items() if k != "runs"},
                         "cross_process_identical": n["determinism_cross_process"]["identical"], "repo_engine_tests": {k: n["repo_engine_tests"][k] for k in ("exit", "pass_lines", "fail_lines")}},
                        script=SCRIPTS / "mission019_native.py", result=pn, model=mc, env=env,
                        note="Linux g++ build of the vendored source, not the shipped MSVC .pyd"))
        im = n["idle_matches"]
        sec.append(item("native engine: IDLE match cost (no actions)", status_for(mc),
                        {"metric": "idle_match_wall_ms (both sides pass every step)", "ms_per_idle_match": im["ms_per_match"], "n": im["n"], "all_terminate": im["all_terminate"]},
                        script=SCRIPTS / "mission019_native.py", result=pn, model=mc, env=env,
                        note="engine stepping cost with NO agent - must not be read as active-agent match performance or decision latency"))
    else:
        sec.append(item("native engine", "BLOCKED" if n else "MISSING", script=SCRIPTS / "mission019_native.py",
                        reason=(n or {}).get("status", "no engine build for this Python: python third_party/clash_royale_env/build.py")))
    sec.append(item("active-agent match performance (win rate, decision latency)", "BLOCKED",
                    reason="needs benchmark_royale_matches.py with real agents, >= 200 side-swapped seeded matches (M017 criteria); not run"))
    sec.append(item("simulator fidelity vs the real game", "BLOCKED", reason="no ground-truth game traces without a game client (excluded)"))
    S["simulators"] = sec

    # 6. reproducibility / regression ---------------------------------------------------------------------------------
    sm, psm = load(rd, "summary.json")
    S["reproducibility"] = [item("offline runner (all experiments + regression suites)", "MEASURED" if sm else "MISSING",
                                 sm and {"counts": sm["counts"], "aggregate": sm["aggregate"], "steps": [(s["step"], s["status"], s["detail"]) for s in sm["steps"]]},
                                 script=HERE / "run_offline_eval.sh", result=psm, env=V["generated_env"] if sm else None,
                                 reason=None if sm else "use: research_cli.py run"),
                            item("Windows entry point run_offline_eval.ps1", "BLOCKED", script=HERE / "run_offline_eval.ps1", reason="no Windows machine attached; not executed")]

    allit = [e for s in S.values() for e in s]
    V["counts"] = {k: sum(e["status"] == k for e in allit) for k in ("MEASURED", "STALE", "MISSING", "BLOCKED")}
    V["evidence_classes"] = {k: sum(e["evidence_class"] == k for e in allit) for k in ("functional", "quality_measured", "author_reported", "none")}
    V["linkage_ok"] = all(e["status"] not in ("MEASURED", "STALE") or ("experiment" in e or "result_file" in e) for e in allit)
    return V


def md(V):
    L = [f"# Offline research view\n", f"Counts: {V['counts']}  ·  linkage complete: {V['linkage_ok']}  ·  generated on {V['generated_env']['platform']}\n"]
    for s, items in V["sections"].items():
        L.append(f"\n## {s}\n\n| status | item | value | experiment (script sha) | model sha (verified) |\n|---|---|---|---|---|")
        for e in items:
            ex = e.get("experiment", {}); m = e.get("model") or {}
            ms = m.get("sha256_recorded") or (m.get("sim.py") or {}).get("sha256_recorded") or m.get("policy_json_sha256_recorded") or ""
            mv = m.get("verified", (m.get("sim.py") or {}).get("verified", ""))
            val = json.dumps(e.get("value"))[:160] if "value" in e else e.get("reason", "")
            L.append(f"| **{e['status']}** | {e['name']} | {val.replace('|', '/')} | {ex.get('script', '')} (now {(ex.get('script_sha256_current') or '')[:10]}, exec {str(ex.get('script_sha256_recorded_at_execution'))[:10]}) | {ms[:10]} {mv} |")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["run", "view", "show"])
    ap.add_argument("--out", default=str(ROOT / "research_out")); ap.add_argument("--results"); ap.add_argument("--yogurt", default="")
    ap.add_argument("--section")
    a = ap.parse_args(argv)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    rc = 0
    if a.cmd == "run":
        rc = subprocess.run(["bash", str(HERE / "run_offline_eval.sh"), str(out)] + ([a.yogurt] if a.yogurt else []), cwd=ROOT).returncode
    if a.cmd in ("run", "view"):
        rd = Path(a.results) if a.results else (out if a.cmd == "run" else RESULTS)
        V = build(rd)
        (out / "research_view.json").write_text(json.dumps(V, indent=2, default=str), encoding="utf-8")
        (out / "research_view.md").write_text(md(V), encoding="utf-8")
        print(f"view: {out / 'research_view.md'}  counts={V['counts']}  linkage_ok={V['linkage_ok']}")
        return rc or (0 if V["linkage_ok"] else 3)
    V = json.loads((out / "research_view.json").read_text(encoding="utf-8"))
    for s, items in V["sections"].items():
        if a.section and s != a.section: continue
        print(f"\n[{s}]")
        for e in items: print(f"  {e['status']:<9} {e['name']}  {json.dumps(e.get('value', e.get('reason', '')))[:110]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
