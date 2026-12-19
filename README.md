# MM2 Trade Utils

## Run the latest release

```luau
loadstring(game:HttpGet("https://github.com/lithium1on/mm2-tradeutils/releases/latest/download/TradeUI.luau"))()
```

The [TradeUI.luau release file](https://github.com/lithium1on/mm2-tradeutils/releases/latest/download/TradeUI.luau) loads [TradeValues.luau](https://github.com/lithium1on/mm2-tradeutils/releases/latest/download/TradeValues.luau) from the same release.

To run two downloaded release files from your local workspace instead, pass the values into the launcher:

```luau
local Values = assert(loadstring(readfile("TradeValues.luau")))()
assert(loadstring(readfile("TradeUI.luau")))(Values)
```

## Build values locally

The source `TradeUI.luau` is a module that accepts the table returned by `TradeValues.luau`.

On Windows, run `buildvalues.bat`. Pick option 1 to refresh Supreme Values with the saved Roblox item catalog, or option 3 to rebuild offline. Option 2 imports a newer Roblox catalog for matching newly released items. Option 4 refreshes chart history and takes longer.

The Python entry point is `python src/update_roblox_values.py`. Install `src/requirements.txt` first and pass `--browser-path` if Chromium needs an explicit path.

## GitHub releases

The [Refresh trade values workflow](.github/workflows/refresh-values.yml) builds and publishes the release when the snapshot, catalog, or UI changes on `main`. You can also rebuild the saved snapshot from the Actions tab.

The Windows task runs `src/publish_daily_snapshot.py` daily while the PC is online and the owner is signed in. It refreshes Supreme Values locally and pushes a snapshot when the generated values change. GitHub Actions then publishes the matching UI and values together. The publisher uses the existing GitHub CLI sign-in.

Each successful refresh can publish both Luau files together. The workflow reuses the saved chart history and Roblox catalog, so import and commit a new catalog when MM2 adds items. To refresh the saved charts, run the full history option locally and commit the updated snapshot. Quote data comes from [Supreme Values](https://supremevalues.com/mm2/).
