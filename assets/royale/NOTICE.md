# Clash Royale mode — third-party parts

- `models/units_M_480x352.onnx`, `models/side.onnx`, `cards/*.jpg` and the detector code in `src/royale/vision/`
  come from **ClashRoyaleBuildABot** (https://github.com/Pbatch/ClashRoyaleBuildABot, commit 6ad4bf9),
  MIT License, Copyright (c) 2022 Peter Batchelor — see `src/royale/vision/LICENSE_BuildABot.md`.
- `cards.json` numbers (hitpoints, damage, speed, range, splash…) are read from the game-data tables published by
  **RoyaleFish** (https://github.com/fabiospalla9-tech/RoyaleFish, `data_16635/`, Apache-2.0) with
  `scripts/build_royale_cards.py`.

Not affiliated with, endorsed by, or representative of Supercell.

## pro.json
Statistics (what answered what, where cards are played, what follows what) counted from the public
IL_Replay dataset (https://huggingface.co/datasets/VanguardX101/IL_Replay, 252,197 games) by
scripts/build_royale_pro.py. Only aggregated counts are shipped, no replay data.

## KataCR dataset (training data, downloaded on the user's PC, not shipped)
Clash-Royale-Detection-Dataset by wty-yy (https://github.com/wty-yy/Clash-Royale-Detection-Dataset), MIT License,
Copyright (c) 2024 wty: real labelled arena pictures and cut-out units used by royale.trainer to train the eyes,
including generated pictures (cut-outs pasted onto arenas, the KataCR "generative dataset" method).

## cards.json: sight, radius, deploy_ms, life_s, mass, levels
From the game's data tables as published by RoyaleAPI (cr-api-data, https://royaleapi.github.io/cr-api-data/),
via the copy kept in hastylmao/Hasty-CR (MIT License, Copyright (c) 2026 HastyCR contributors), merged by
scripts/build_royale_stats.py. Body blocking, tower-reading smoothing and the legal-tile mask follow ideas from
Hasty-CR and advaynathany/alphaclash (MIT); no code copied.

## pro_wins.json
Results (victory / defeat, side-corrected), decks and card plays of the 252k RoyaleAPI Path-of-Legends replays in
VanguardX101/IL_Replay, joined game by game by scripts/build_royale_wins.py: how often each answer, deck and
attack combo won. Only aggregated counts are shipped.

## cards/ (berserker, boss_bandit, goblin_curse, goblin_demolisher, goblin_machine, goblinstein, suspicious_bush, vines, rune_giant, spirit_empress, void)
Card pictures from RoyaleAPI's cr-api-assets (https://github.com/RoyaleAPI/cr-api-assets), cropped to the bot's
card format. Elixir costs of Rune Giant / Spirit Empress / Void worked out from the replays' deck average elixir.

## attack_atlas.json, the evolutions' numbers, the recent pro plays in pro.json
attack_atlas.json: scripts/build_royale_attack_atlas.py (simulated against the defenses of the replays).
cards.json "evo": RoyaleFish data_16635 card_logic (Apache-2.0), scripts/build_royale_stats.py --evo.
pro.json "place" also holds 11k recent pro plays from hastylmao/Hasty-CR data/vod (MIT), scripts/build_royale_vod.py.

## cards/*_ev1.jpg, *_hero.jpg, *_hero_ev1.jpg
The evolved and hero card pictures: RoyaleAPI cr-api-assets (cards-150), https://github.com/RoyaleAPI/cr-api-assets,
under Supercell's Fan Content Policy (https://supercell.com/en/fan-content-policy/); scripts/import_card_variants.py.
bowler_hero.jpg: cut from the user's own deck screenshot (not in cr-api-assets yet).

## engine/ (the battle engine)
clash_royale_env: itzik123/ClashRoyaleAi (MIT), vendored unchanged in third_party/clash_royale_env (see its README
for the commit); built for Windows by .github/workflows/royale_engine.yml. Used by src/royale/engine.py.

## models/elixir_digits.onnx
Elixir digit reader (CTC) from ClashRoyaleBuildABot's model release (https://huggingface.co/PBatch23888/clashroyale,
file SHA-256 39b8ef9a1f0bd1ba1e2c8b4410990928c4e9bfcd85773ee6df1cc746b45b8f92), MIT License, Copyright (c) 2022
Peter Batchelor. Run with OpenCV DNN by src/royale/perception/elixir.py.

## models/card_embedder.onnx, models/card_embeddings.npz
Card-art embedder and the reference embeddings of every card's base and evolved art, from ClashRoyaleBuildABot's
model release (https://huggingface.co/PBatch23888/clashroyale), MIT License, Copyright (c) 2022 Peter Batchelor.
File SHA-256: card_embedder.onnx 54e92ad95c049ac807c8739e0d794aa370b4f34ec713188ee17e185c6b8bb9e4, card_embeddings.npz 76e024955f247d96bc788cbe7541b898715b6e55d631e48f4f70d7b887088cfc. Run with OpenCV DNN by
src/royale/perception/card_forms.py to tell an evolved hand card from its base form.

## tests/fixtures/royale_cards/katacr_*.jpg
Card crops from the KataCR Clash Royale detection dataset (https://github.com/wty-yy/Clash-Royale-Detection-Dataset),
MIT License, Copyright (c) wty-yy. Used only by tests/test_card_forms.py.

## models/tower_hp_digits.onnx
Tower HP digit reader (CTC) from ClashRoyaleBuildABot's model release (https://huggingface.co/PBatch23888/clashroyale,
file SHA-256 74b5357ad631a8898f09a3fb011c4eabf84f099b13e2644d8f0a2c6f09cda760), MIT License, Copyright (c) 2022
Peter Batchelor. Run with OpenCV DNN by src/royale/perception/king_hp.py to read each King tower's HP.
