# START HERE (offline, Linux x86_64)

```bash
unzip CHATGPT_RESEARCH_HANDOVER_v1.zip && cd CHATGPT_RESEARCH_HANDOVER
sha256sum -c SHA256SUMS.txt --quiet            # integrity: no output = OK
bash runtime/install.sh python3                 # or python3.10 / 3.11 / 3.12 / 3.13 ; no network used (--no-index)
bash tests/run_smoke.sh                         # all steps PASS -> environment matches the research record
.venv/bin/python simulator/workspace/research/mission-012/research_cli.py view --out smoke_out   # evidence view
```

**If you have no `venv` or `pip`:**
```bash
python3 -m pip install --no-index --find-links runtime/wheels/common --find-links runtime/wheels/cp3XX -r requirements/requirements.txt
```
Then copy the files from `models/` into `simulator/workspace/assets/royale/`, as `install.sh` does.

**Native engine:**
- **Python 3.11, 3.12, 3.13:** a prebuilt `.so` is used automatically.
- **Python 3.10:** you need g++ (C++20) plus the `python3.10-dev` headers. Then run `bash runtime/install.sh python3.10`; with g++ present it builds the engine from `simulator/workspace/third_party/clash_royale_env`.
- **No compiler:** the native steps are skipped, and everything else still works.

**Next:** read `README.md`, then `reports/VALIDATION_CHECKLIST.md`, then `HANDOVER_STATUS.json` → `open_research`.
