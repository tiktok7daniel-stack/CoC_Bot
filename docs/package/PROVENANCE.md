# Provenance

Everything in this folder, where it comes from and under which licence. The full third-party notes of the
Clash Royale assets are in `LICENSES/assets-royale-NOTICE.md`.

| Part | Source | Licence |
|---|---|---|
| Clash Farmer code (app/src) | this project | `LICENSES/Clash-Farmer-LICENSE.txt` |
| Card numbers, evolutions, hero abilities, projectiles (`assets/royale/card_intel.json`) | RoyaleFish data_16635 (game data 16.635.1) | Apache-2.0 (`RoyaleFish-LICENSE.txt`, `RoyaleFish-NOTICE.txt`) |
| Card cost check and playability (17.456) | CRForge game tables (voonhous/crforge) | Apache-2.0 (`CRForge-LICENSE.txt`, `CRForge-NOTICE.txt`) |
| Simulator used for evaluation | CRForge (outside this folder, `C:/AI/...`) | Apache-2.0 |
| Battle engine (`third_party/clash_royale_env`) | itzik123/ClashRoyaleAi | MIT (`ClashRoyaleEnv-LICENSE.txt`) |
| Detectors, card embedder, card pictures, card names | ClashRoyaleBuildABot | MIT (`ClashRoyaleBuildABot-LICENSE.md`) |
| Evolution / hero card pictures | RoyaleAPI cr-api-assets | Supercell Fan Content Policy |
| Card stats extras | RoyaleAPI cr-api-data via Hasty-CR | MIT |
| pro.json, pro_wins.json (aggregated counts only) | VanguardX101/IL_Replay | dataset terms; no replay data shipped |
| Meta deck compositions (`assets/royale/decks/meta_decks.json`) | card ids and evolution / hero slots of a public meta deck list, as found in a third-party app's showcase file (SHA-256 prefix in the file) | game facts only; that app's names, ranks, notes and simulator results were **not** copied |

Not taken from RoyaleMind (read-only reference, no licence): code, interface, logo, artwork, models, weights,
keys, authentication, memory readers, server clients, results. RoyaleMind was not run.

Not affiliated with, endorsed by, or representative of Supercell. Clash Royale is a trademark of Supercell.
