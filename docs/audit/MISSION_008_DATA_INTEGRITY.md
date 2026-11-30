# MISSION 008 — Data integrity and independent model quality

**Base:** production `1ab6b84` (unchanged).
- Read-only on: the code (`src/royale/trainer.py`), the user's PC training report in the learning repo (`inbox/training/clash.json`, commit `85802a1`, 2026-11-22 15:05 PST, final), and the container's leftover files.
- No weights, datasets, production code or user files were changed. Nothing downloaded, nothing trained.

## 1. Split contamination: what is measured, what is computed, what is blocked
| # | Item | Result | Status |
|---|---|---|---|
| C1 | The user's PC `train_list.txt` / `val_list.txt` | not in this environment | **BLOCKED**: procedure in §5 |
| C2 | Split lists present here: `/tmp/tmpblpgj45e/{train,val}_list.txt` (sha `0434296624216a63…` / `b8a8ed341852c3ef…`, written 2026-11-22 16:42 by an **earlier cloud-session trainer run**, small fixture: "hf: 5,000 training, 500 test; kcr: 400 / 30; rf_clash: 300") | val (50 listed): **hf_ 20 (40%)**, kcr_ 30 (60%), others 0. Train (1,000): hf 350, kcr 350, rf 300 | PASS (measured). **Not the user's data**: it only demonstrates the mechanism end to end |
| C3 | `_split` behaviour (exact code logic, `trainer.py:288-294`) on representative names | hf_ 12.1% → val; kcr_ 12.0% → val; kcrsyn_ 0%; rf_ 0%; own_ 0% | PASS (measured on the code) |
| C4 | How val is assembled (`trainer.py:1065-1068`) | **all `kcr` val frames first, then the other sources (mostly `hf_`) fill up to `VAL_MAX = 3000`** (`trainer.py:961`) | VERIFIED (code) |
| C5 | PC composition (from `clash.json`) | KataCR: **6,966 real** + 8,000 generated. SudhishNeel: **11 `synthetic_arena` parquet parts done** (frame count not recorded in the report). Roboflow `rf_` sets: train only. "My battles: 0" | VERIFIED (report) |
| C6 | **Estimated PC val composition** | kcr_ names are `kcr_0…kcr_6965` → by C3's exact rule **835** go to val. If the 11 hf parts hold ~2,500 frames each (`trainer.py` header), ~3,325 hf_ go to val, so val = 835 kcr + **2,165 hf** = 3,000 → **≈ 72% synthetic composites** | **ESTIMATE** (one assumption: 2,500 frames per part). Exact via §5 |
| C7 | Synthetic backgrounds drawn from val frames | KataCR real = 6,966 < `n_real = 8000`, so `pool = jpgs[8000:] or jpgs` falls back to **all** real frames, val included (`trainer.py:~511`) | **CONFIRMED** (code + PC report numbers) |
| C8 | Exact train↔val duplicates | not measurable without the PC files | **BLOCKED** |

**Synthetic contamination ≠ duplication:**
- C2/C3/C6 show **synthetic images in a "real-only" val**. That is a composition problem: the metric partly measures performance on composites.
- C7 shows **val frames reused as backgrounds for training images**: real leakage of the background pixels, though not identical images.
- Exact duplicates and same-match neighbours (Mission 005B L3) are **not measured**.

## 2. Provenance
| Asset | Identity | Source-group id preserved? |
|---|---|---|
| Base detector | `cr_detector_v8.pt` sha256 `af0046fc…91cfa` = SudhishNeel v8 (Mission 007 N1), downloaded by `trainer.py:35` | — |
| User's fine-tuned detector | `%USERPROFILE%\.CoC_Bot\royale_train\runs\finetune\weights\best.pt` (path from `clash.json`); sha unknown | — |
| KataCR real frames | `kcr_{n}`: **the source path `part2/<match>/…` is discarded** | **NO** |
| SudhishNeel synthetic | `hf_{image_id}`; the parquet has `image_id`, and the dataset documents per-video ids for its real labels, but `synthetic_arena` frames are composites of YouTube backdrops | partial (image_id only); backdrop video unknown |
| Roboflow sets | `rf_…`, always train | — |
| User battles | none used | — |

Independence cannot be inferred from filenames. Every val image's group is **UNKNOWN**, except that it is not from the user's battles.

## 3. Original results (preserved for comparison)
From `clash.json` `prog` (format `[mAP50-95, mAP50]`):
- base (SudhishNeel v8): mAP50 **0.5814**, mAP50-95 0.3824;
- finetune (all data): **0.9181** / 0.6732;
- finetune on real: 0.9177 / 0.6723;
- model soups: 25% → 0.6755, 50% → 0.8027, 75% → 0.8980 (all data);
- hand classifier: 0.9948 (real n = 8,004: top-1 0.9945; made n = 3,456: 0.9861).

All of these were measured on the contaminated val (C4–C7). The SudhishNeel author reports v8 "phone-frame mAP50 0.839" on **their** set, which is a different benchmark; the two numbers are not comparable.

## 4. Offline evaluation
| Measurement | Status | Reason |
|---|---|---|
| user model on existing val | **BLOCKED** | weights and val images only on the PC |
| user model on the real-only subset (`kcr_` val) | **BLOCKED** | same. Even then **not independent**: same KataCR matches in train (L3), val frames used as backgrounds (C7), and model selection was done on this val |
| independently held-out source groups | **BLOCKED** | none exist locally. SudhishNeel video-level labels exist upstream (download not authorized) |
| base v8 (container copy) | **NOT RUN** | no labelled data here |

No difference between metrics is attributed to contamination: none was measured.

## 5. Read-only procedure for the user's PC (PowerShell, nothing modified)
```powershell
$R = "$env:USERPROFILE\.CoC_Bot\royale_train"
foreach ($f in "train_list.txt","val_list.txt") {
  "== $f"
  Get-Content "$R\$f" | ForEach-Object { $n = Split-Path $_ -Leaf; if ($n -match '^(hf|kcrsyn|kcr|own|rf)_') { $Matches[1] } else { 'unknown' } } |
    Group-Object | Select-Object Count, Name | Sort-Object Count -Descending
}
Select-String -Path "$R\train.log" -Pattern "on disk:" | Select-Object -Last 10     # exact per-source counts
Get-FileHash -Algorithm SHA256 "$R\runs\finetune\weights\best.pt","$env:USERPROFILE\.CoC_Bot\models\cr_detector_v8.*"
# exact duplicates between train and val (content hash), read-only:
$h = @{}; Get-Content "$R\train_list.txt" | ForEach-Object { $h[(Get-FileHash $_ -Algorithm SHA256).Hash] = 1 }
(Get-Content "$R\val_list.txt" | Where-Object { $h.ContainsKey((Get-FileHash $_ -Algorithm SHA256).Hash) }).Count
```
The last loop hashes about 63k files, which takes minutes. Then, if authorized, the real-only re-score: `yolo val model=<best.pt> data=<yaml listing only the kcr_ val images> imgsz=800` (read-only on the weights; writes a `runs/` folder).

## 6. Licensing
- **SudhishNeel model and dataset: `license: other`, with no terms published** (HF cardData and README checked; Mission 007).
- **Accessible ≠ licensed.** Public weights grant no stated right to redistribute, modify or use them commercially.
- Clash Farmer downloads the base at runtime **and fine-tunes and uses a derivative**. Whether shipping or using that derivative is allowed is **UNKNOWN**.
- Separately, all Ultralytics-trained weights carry an AGPL stamp (Mission 004).

**Draft permission request (not sent; for the owner to send):**
> Hello, I develop a non-commercial, offline research project (Clash Farmer) that uses your Hugging Face model `SudhishNeel/clash-royale-detector` (v8/best.pt) as the starting point for a fine-tuned Clash Royale arena detector, and frames from your dataset `SudhishNeel/clash-royale-detection` (`synthetic_arena`) for training. Both are marked `license: other` without published terms. Could you tell us under which terms we may (1) use the weights and data for training, (2) distribute a model fine-tuned from v8 inside our application, and (3) whether attribution text is required? We would also value guidance on which videos are safe to use as a held-out test set. Thank you.

## 7. Blockers and next step
**Blockers:**
- the PC split lists, weights and logs (§5);
- an independent labelled set (needs an authorized download of SudhishNeel video-level labels for videos not in our training, or the user's own labelled battles);
- licence answers (§6).

**Next:** run §5 on the PC. It replaces estimate C6 with exact counts and gives the model identities. It is read-only and takes about 10 minutes.
