# strategies/

One description file per strategy. The Go code stays in `internal/strategy/`
(moving it would break the build); every strategy is switched on by flags in a
params JSON file in `params/`, so strategies can be mixed and compared.

| Strategy | Who | Code | Flags | Params file |
|---|---|---|---|---|
| [clod-supply](clod-supply.md) | Claudiu | supply.go | Sup* | params/clod-supply.json |
| auction v2 | Claude | auction.go | Auc* | params/auction-v2.json |
| two-phase auction + price memory | Claude | auction.go, learn/market.go | AucTwoPhase, AucMarketMemory | params/two-phase.json (= combo + these) |
| adaptive pricing | Ana | pricing.go, learn/rivals.go | Prc* | (only in combo.json for now) |
| everything together | all | all | Auc* Sup* Prc* | params/combo.json |
| two-phase + cash fix | Claude | supply.go, spice.go | SupTickBudget, SupOverflowCancel | params/two-phase-fix.json |
| [clod-long](clod-long.md) | Claudiu | supply.go | combo, SupQuietDuration 0 (full-length contracts) | params/clod-long.json |
| [clod-quiet](clod-quiet.md) | Claudiu | supply.go | combo, SupRushPremium 0 | params/clod-quiet.json |
| [clod-shelf](clod-shelf.md) | Claudiu | supply.go | combo, SupProtectShelf on | params/clod-shelf.json |
| [clod-pricing](clod-pricing.md) | Claudiu | pricing.go | combo without Sup* | params/clod-pricing.json |

## Rules for teammates (Claudiu / Codex, Ana / Codex)

Read this before you change anything.

1. **Start from a fresh branch** off the latest spicebot-local:
   `git fetch origin && git checkout -b <you>-strategies origin/spicebot-local`.
   Do NOT reuse old branches (`clod`, `integration/clod-strategie`): they delete
   CLAUDE.md / GEMINI.md.
2. **Only add or change these files:**
   - `spicebot/strategies/<name>.md` (new strategy descriptions)
   - `spicebot/params/<name>.json` (new params files, existing flags only)
   - Claudiu only: `spicebot/internal/strategy/supply.go` and `supply_*_test.go`
3. **Do not touch** anything else: `auction.go`, `pricing.go`, `spice.go`,
   `params.go`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, scripts, other people's
   params files. If a new flag is needed, ask Ancusi; Claude adds it to `params.go`.
4. Before pushing: `cd spicebot && go vet ./... && go test ./...` must pass.
5. Push only your own branch, then open a PR into `spicebot-local`. Never push
   directly to `spicebot-local`. Claude reviews and Ancusi merges.

## How to format the files

### 1. Params file: `params/<name>.json`

- Plain JSON object, one key per flag. Key names are exactly the field names in
  `internal/params/params.go` (case-sensitive, e.g. `"SupRushPremium"`).
- Only list what you change: missing keys keep their default from `Default()`.
- **Unknown or misspelled keys make the file fail to load** (the bot logs
  `bad --params file`). New flags must be added to `params.go` first.
- Types: `true`/`false` for bools, numbers for the rest (no quotes, no `%`).
  Fractions are 0..1; out-of-range values are clamped with a warning in the log.
- No comments in JSON. Explain the file in its `strategies/<name>.md` instead.
- Nothing map-specific (no store names, prices, team counts): ratios and
  switches only, the bot reads the map at runtime.
- File name: lowercase with dashes, `<owner>-<area>.json`, e.g. `clod-supply.json`.
  `scripts/run-local-game.sh` takes it as a plain file name (no folder path).

Example:

    {
      "SupSplitOrders": true,
      "SupRushPremium": 0.1
    }

### 2. Description file: `strategies/<name>.md`

Same name as the params file. Keep it short, with these parts:

1. **What it does** (1-3 lines)
2. **Code**: files and functions it uses
3. **Tests**: test file(s)
4. **Params file** and a **Flags** table: flag, type, value used, meaning
5. **Known result**: test games so far (score, place, how many games)
6. **Run it**: the run-local-game.sh command

See [clod-supply.md](clod-supply.md) for an example.

### Adding a new strategy

1. Code behind a new flag in `params.go` (default = off, old behaviour unchanged) + a test. Teammates: ask first (rule 3 above).
2. `params/<name>.json` with the flag on.
3. `strategies/<name>.md` as above, and a row in the table at the top of this file.
4. `go test ./...` passes, then commit on your branch and open a PR into spicebot-local.
