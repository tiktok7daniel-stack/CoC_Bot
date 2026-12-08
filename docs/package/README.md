# Clash Farmer Ultimate 7.0.0-dev

## بالعربي

**التشغيل:** دبل كليك على `Clash Farmer Ultimate.bat`. الواجهة القديمة: `Clash Farmer Classic.bat`.
مفيش مفاتيح ولا اشتراكات ولا تسجيل دخول: كل الموديلات بتشتغل على جهازك.

- `app/` البرنامج نفسه (نفس الكود بتاع الفرع `local/ultimate-7.0`، الـ commit مكتوب في `PACKAGE.json`).
- `runtime/python/` بايثون خاص بالنسخة دي ومعاه كل المكتبات: مش محتاج تثبت حاجة.
- `docs/ultimate-7.0.md` إيه اللي اتضاف، وإيه اللي اتقاس واتأكد منه، وإيه اللي لسه محتاج تجربة حقيقية.
- `reports/` نتايج الاختبارات والقياسات. `LICENSES/` الرخص ومصادر كل حاجة.
- `Run Tests.bat` بيشغل كل الاختبارات. `Check Package.bat` فحص سريع إن الكروت والديكات بتتقري.

النسخة المستقرة المتثبتة (`Desktop\src`) **ماتلمستش**. لو حصلت أي مشكلة شوف `docs/RECOVERY.md`.

**مهم:** النسخة دي متجربتش في ماتشات حقيقية لسه. الأجزاء الجديدة (توقع المقذوفات، توقع ديك الخصم) شغالة
في وضع الظل (Shadow): بتتحسب وتتسجل بس، ومفيش ولا كارت بيتلعب بسببها.

## English

Start: `Clash Farmer Ultimate.bat` (classic window: `Clash Farmer Classic.bat`). No keys, subscriptions or sign-in:
every model runs on this PC.

- `app/` the program at the commit in `PACKAGE.json` (branch `local/ultimate-7.0`), with an `ULTIMATE` marker.
- `runtime/python/` its own Python with every package: nothing to install.
- `docs/ultimate-7.0.md` what was added, what is verified, recorded, experimental, not run or rejected.
- `reports/` evaluation results and test logs; `LICENSES/` licences and provenance.
- `Run Tests.bat` runs the test suite; `Check Package.bat` checks that cards and decks load.

The installed stable version (`Desktop\src`) was not touched. If anything goes wrong: `docs/RECOVERY.md`.

**Not yet tested in real matches.** The new projectile and opponent-deck parts run in SHADOW: computed and
logged, never playing a card.

### Needs on this PC (outside this folder)
- An emulator (LDPlayer 9 or MuMu) with Clash Royale, and ADB (LDPlayer's `adb.exe` is found by itself).
- Optional models outside the app, found where they already are: Clash-AI (CR-Bot, Native), FirstLight, CRForge
  (`C:/AI/...`), and trained models in `%USERPROFILE%\.CoC_Bot\models`. A model whose files are missing shows
  "needs files" on the AI Models page; the app still starts.
- Settings, sessions, custom decks and favourites are in `%USERPROFILE%\.CoC_Bot\` (shared with the stable app).
