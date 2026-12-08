# Recovery

## The Ultimate window does not open
1. Run `Check Package.bat`: it prints the card and deck counts, or the error.
2. Start the classic window: `Clash Farmer Classic.bat` (same program, `CF_UI=classic`).
3. The start log is written by the app to `%USERPROFILE%\.CoC_Bot\window.log` (newest lines at the end).

## Back to the stable version
Nothing here replaced it. Start it the usual way (`Desktop\Clash Farmer.lnk`, folder `Desktop\src`).
Settings are shared in `%USERPROFILE%\.CoC_Bot\`: a copy taken before the 6.13 tests is
`app_settings.before-6.13rc-camp.json`; copy it over `app_settings.json` to return to it.

## Theme or layout
The Ultimate theme is saved as `ultimate_theme` in `app_settings.json`; Ctrl+T switches light / dark.

## Rebuild this folder
From the source checkout (branch `local/ultimate-7.0`):
`python scripts/build_ultimate_package.py "%USERPROFILE%\OneDrive\Desktop\Clash Farmer Ultimate" --replace`
It refuses uncommitted changes and refuses to write into the stable install.

## Return the code to before 7.0
Git tag `backup/pre-ultimate-c11847a` is the state before any 7.0 change:
`git checkout -b restore backup/pre-ultimate-c11847a`.

## Custom decks or favourites lost
They live in `%USERPROFILE%\.CoC_Bot\royale_decks.json` (written atomically). Test cases from Replay Analysis:
`%USERPROFILE%\.CoC_Bot\replay_cases\`.

## Emergency stop during play
F9 (or the red Emergency stop on Play) stops the model at once.
