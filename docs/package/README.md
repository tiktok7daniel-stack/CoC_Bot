# Clash Farmer Ultimate 7.1.0-dev

## بالعربي

**التشغيل:** دبل كليك على `Clash Farmer Ultimate.exe` (أو الاختصار اللي على سطح المكتب). الواجهة الجديدة
هي الأساسية، ومش محتاج Node.js ولا أي أدوات تطوير: الواجهة متبنية جاهزة جوه `app/web/dist`.
الواجهة القديمة بتاعة Qt: `Clash Farmer Ultimate (Qt face).bat`. الشكل الكلاسيكي: `Clash Farmer Classic.bat`.
مفيش مفاتيح ولا اشتراكات ولا تسجيل دخول: كل الموديلات بتشتغل على جهازك.

- `app/` البرنامج نفسه (الـ commit مكتوب في `PACKAGE.json`).
- `runtime/python/` بايثون خاص بالنسخة دي ومعاه كل المكتبات.
- `external/` نسخ من المحركات والموديلات والأوزان اللي البرنامج بيستخدمها (Clash-AI / CR-Bot، FirstLight،
  RoyaleFish، FirstLight-Zero، CRForge، scrcpy). الـ Launcher بيوجّه البرنامج للنسخ دي، فالأصول اللي في `C:\AI` ماتتلمسش.
- `docs/ui-7.1.md` الواجهة الجديدة: الأدوات والاختبارات والقياسات. `docs/ultimate-7.0.md` اللي قبلها.
- `reports/` نتايج الاختبارات. `LICENSES/` الرخص ومصادر كل حاجة.

الإعدادات والجلسات والديكات بتاعتك والموديلات اللي دربتها موجودة في `%USERPROFILE%\.CoC_Bot\` ومشتركة مع
النسخ التانية (عشان التاريخ يفضل واحد). النسخة المستقرة (`Desktop\src`) والنسخ القديمة ماتلمستش.

**مهم:** متجربتش في ماتشات حقيقية لسه. ماحدش بيبدأ لوحده: مفيش ماتش ولا تدريب غير لما تدوس Start.
F9 بيوقف كل حاجة في أي وقت.

## English

Start: `Clash Farmer Ultimate.exe` (or the Desktop shortcut). The web face is the default; no Node.js or developer
tools are needed (the page is pre-built in `app/web/dist`). Qt face: `Clash Farmer Ultimate (Qt face).bat`;
classic window: `Clash Farmer Classic.bat`. No keys, subscriptions or sign-in.

- `app/` the program at the commit in `PACKAGE.json`; `runtime/python/` its own Python with every package.
- `external/` copies of the engines, models and weights the app uses (Clash-AI / CR-Bot, FirstLight, RoyaleFish,
  FirstLight-Zero, CRForge with its Python and cache, ClashMaster, FirstLight release, scrcpy), without Git history, training runs,
  recordings, datasets, logs or any `.env`/key file. The launcher points the app at them (`CLASH_FARMER_*`).
- `docs/ui-7.1.md` the web interface; `docs/ultimate-7.0.md` the release before it. `reports/`, `LICENSES/`.
- `Run Tests.bat` runs the test suite; `Check Package.bat` checks that cards and decks load.

### Needs on this PC (outside this folder)
- An emulator (LDPlayer 9 or MuMu) with Clash Royale; ADB is found by itself.
- The Python 3.11 / 3.12 installs the engines' own environments were made with (they stay installed on this PC),
  and Java for CRForge's simulator.
- Settings, sessions, custom decks, favourites and self-trained models: `%USERPROFILE%\.CoC_Bot\` (shared with the
  other versions).

**Not yet tested in real matches.** Nothing starts by itself; F9 stops everything.
