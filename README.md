# MM2 Trade Utils

Download [TradeUI.luau](https://github.com/lithium1on/mm2-tradeutils/releases/latest/download/TradeUI.luau) and [TradeValues.luau](https://github.com/lithium1on/mm2-tradeutils/releases/latest/download/TradeValues.luau) from the same release. The UI takes the table returned by the values module.

```luau
require(TradeUI)(require(TradeValues))
```

## Build values locally

On Windows, run `buildvalues.bat`. Pick option 1 to refresh Supreme Values with the saved Roblox item catalog, or option 3 to rebuild offline. Option 2 imports a newer Roblox catalog for matching newly released items. Option 4 refreshes chart history and takes longer.

The Python entry point is `python src/update_roblox_values.py`. Install `src/requirements.txt` first and pass `--browser-path` if Chromium needs an explicit path.

## GitHub releases

Push the source to `main` to enable the [Refresh trade values workflow](.github/workflows/refresh-values.yml). It runs every day at 06:17 UTC and on changes to the build inputs or UI. You can also run it from the Actions tab. The manual **Build from the repository snapshot** option can publish the bundled snapshot without contacting Supreme Values.

Each successful refresh can publish both Luau files together. The workflow reuses the saved chart history and Roblox catalog, so import and commit a new catalog when MM2 adds items. To refresh the saved charts, run the full history option locally and commit the updated snapshot. Quote data comes from [Supreme Values](https://supremevalues.com/mm2/).
