# Crownlab 8.0.0-dev

## بالعربي

**التشغيل:** دبل كليك على `Crownlab.exe` (أو اختصار Crownlab اللي على سطح المكتب). بتظهر شاشة البداية فيها
المرحلة الحقيقية اللي البرنامج فيها، وبتقفل لوحدها أول ما البرنامج يجهز. مش محتاج Node.js ولا أي أدوات تطوير:
الواجهة متبنية جاهزة جوه `app/web/dist`. الواجهة القديمة بتاعة Qt: `Crownlab (Qt face).bat`. الشكل الكلاسيكي:
`Crownlab Classic.bat`. مفيش مفاتيح ولا اشتراكات ولا تسجيل دخول: كل الموديلات بتشتغل على جهازك.

- `app/` البرنامج نفسه (الـ commit مكتوب في `PACKAGE.json`).
- `runtime/python/` بايثون خاص بالنسخة دي ومعاه كل المكتبات.
- `external/` نسخ من المحركات والموديلات والأوزان اللي البرنامج بيستخدمها (Clash-AI / CR-Bot، FirstLight،
  RoyaleFish، FirstLight-Zero، CRForge، scrcpy). الـ Launcher بيوجّه البرنامج للنسخ دي، فالأصول اللي في `C:\AI` ماتتلمسش.
- قسم CRForge جوه البرنامج بيفتح شباك CRForge الأصلي نفسه كجزء من شباك Crownlab (محتاج Java على الجهاز).
- `docs/crownlab-8.0.md` اللي اتغير في النسخة دي. `reports/` نتايج الاختبارات. `LICENSES/` الرخص ومصادر كل حاجة.

الإعدادات والجلسات والديكات بتاعتك والموديلات اللي دربتها موجودة في `%USERPROFILE%\.CoC_Bot\` ومشتركة مع
النسخ التانية (عشان التاريخ يفضل واحد). النسخة المستقرة (`Desktop\src`) والنسخ القديمة ماتلمستش.

**مهم:** متجربتش في ماتشات حقيقية لسه. ماحدش بيبدأ لوحده: مفيش ماتش ولا تدريب غير لما تدوس Start.
F9 بيوقف كل حاجة في أي وقت.

## English

Start: `Crownlab.exe` (or the Crownlab Desktop shortcut). The splash shows the real startup stage and closes when
the app is ready. No Node.js or developer tools are needed (the page is pre-built in `app/web/dist`). Qt face:
`Crownlab (Qt face).bat`; classic window: `Crownlab Classic.bat`. No keys, subscriptions or sign-in.

- `app/` the program at the commit in `PACKAGE.json`; `runtime/python/` its own Python with every package.
- `external/` copies of the engines, models and weights the app uses (Clash-AI / CR-Bot, FirstLight, RoyaleFish,
  FirstLight-Zero, CRForge with its Python and cache, ClashMaster, FirstLight release, scrcpy), without Git history, training runs,
  recordings, datasets, logs or any `.env`/key file. The launcher points the app at them (`CLASH_FARMER_*`).
- The CRForge section opens CRForge's own window as a part of Crownlab's window (Java needed on this PC).
- `docs/crownlab-8.0.md` what this version changed. `reports/`, `LICENSES/`.
- `Run Tests.bat` runs the test suite; `Check Package.bat` checks that cards and decks load.

### Needs on this PC (outside this folder)
- An emulator (LDPlayer 9 or MuMu) with Clash Royale; ADB is found by itself.
- The Python 3.11 / 3.12 installs the engines' own environments were made with (they stay installed on this PC),
  and Java (JDK 21) for CRForge's window.
- Settings, sessions, custom decks, favourites and self-trained models: `%USERPROFILE%\.CoC_Bot\` (shared with the
  other versions).

**Not yet tested in real matches.** Nothing starts by itself; F9 stops everything.
