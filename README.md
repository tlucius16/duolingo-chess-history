# Duolingo Chess History

Browser extension that allows you to export your Duolingo Chess games as PGN files.

<p align="center">
    <img src="https://github.com/JohnVitor-Dev/duolingo-chess-history/blob/e976de3c22cb547157c591c4cf4317b6e3735455/duolingo-chess-history.png" alt="Screenshot of the extension in action" width="600">
</p>

## Features

- Export individual games as `.pgn`
- Copy games directly as PGN
- Converts Duolingo's UCI move history to standard chess notation
- Works directly from the Duolingo Chess match history
- Finds each game by its match id, and shows no button when it cannot tell which game a row is
- Adds the date and time of the game (UTC)
- Supports Firefox and Chromium-based browsers

## Installation

### Firefox

1. Clone the repository:
    ```
    git clone https://github.com/JohnVitor-Dev/duolingo-chess-history.git
    ```
2. Open Firefox and go to: `about:debugging#/runtime/this-firefox`.
3. Click Load Temporary Add-on...
4. Select the `manifest.json` file from the cloned repository.
5. Open https://www.duolingo.com/chess-matches.
6. The **Export PGN** and **Copy PGN** buttons will appear on your games.
>Note: Firefox loads the extension temporarily. It will be removed when Firefox is restarted.
>Firefox does not support loading unpacked extensions permanently.

### Chromium-based browsers

1. Clone the repository:
    ```
    git clone https://github.com/JohnVitor-Dev/duolingo-chess-history.git
    ```
2. Open the browser's extension page:
   - Chrome: `chrome://extensions/`
   - Edge: `edge://extensions/`
   - Opera: `opera://extensions/`
3. Enable **Developer mode**.
4. Click **Load unpacked** and select the cloned repository.
5. Open https://www.duolingo.com/chess-matches.
6. The **Export PGN** and **Copy PGN** buttons will appear on your games.

## Bulk export and analysis (Python + Julia)

Separate from the extension: export every match at once, then analyse them with Stockfish.

```
exporter/   Python: download raw match JSON, check the schema, write games.pgn
analysis/   Julia: replay moves, Stockfish evals (cached), metrics, tables, plots
config/duolingo.json   how Duolingo's fields are interpreted (shared by both)
data/       everything downloaded or computed (git-ignored)
```

### Setup

```
python -m venv .venv && .venv\Scripts\activate      # or: source .venv/bin/activate
pip install -r requirements.txt                      # requirements-dev.txt adds pytest
julia --project=analysis -e "using Pkg; Pkg.instantiate()"
```

Credentials are read from the environment only (or from a git-ignored `.env`; see
`.env.example`). Set `DUOLINGO_JWT` to the value of the `jwt_token` cookie from a signed-in
duolingo.com tab; the user id is then taken from the token, or set `DUOLINGO_USER_ID`.
Optionally set `DUOLINGO_USERNAME` (your name in the PGN). Phase 2 needs a
[Stockfish](https://stockfishchess.org/download/) binary: put it on `PATH` or set `STOCKFISH_PATH`
(in the environment or in `.env`; the analysis reads only that key from `.env`).

### After playing: update everything

```
python exporter/cli.py update
```

This downloads new games, rewrites the PGN, runs the analysis if there are new games, rebuilds the puzzles and the
practice page (all described below), and prints what changed since last time. Downloads and evaluations are cached,
so only new games cost time. `--offline` skips the download; `--force` reruns the analysis, for example after a
change in `config/duolingo.json`. It stops at the first step that fails, with that step's exit code.

### Phase 1: export

```
python exporter/cli.py export --max-new 5   # trial run: list + 5 matches
python exporter/cli.py survey               # check what the API actually returned
python exporter/cli.py export               # everything else (~1 request/s, resumable)
python exporter/cli.py pgn                  # data/games.pgn
```

* `data/raw/{matchId}.json` holds the verbatim match-list entry and match detail. Matches
  already on disk are never fetched again, and in-progress matches are not saved.
* Requests are spaced at least 1 s apart, including retries. 429/5xx/network errors back off
  exponentially, honouring `Retry-After`.
* The exporter **stops** when the API rejects the credentials (exit code 2) or a response does
  not match the expected shape (exit 3; the payload is kept in `data/invalid/`). It never
  guesses.

**How results are read.** `detail.match.outcome` is the winner's colour or `draw`
(`white`→1-0, `black`→0-1, `draw`→½-½). This mapping was verified on a real export of 279
matches: every one agreed with the match list's own player-relative `result` + `userColor`,
and every checkmate and stalemate agreed with the board. The checks stay on. An unmapped
value, or a result that contradicts the match list or a checkmate/stalemate on the board,
stops both `pgn` and the analysis. Rerun `survey` after a fresh export to see the evidence.

* **Dates:** Duolingo sends no start time, so dates come from the first entry of
  `moveTimestamps` (UTC; see `timestamp_fields` in `config/duolingo.json`).
* **Bots:** they have no name, so they appear as `Duolingo bot <model id>`, with
  `WhiteType`/`BlackType "program"` and a `DuolingoBot` tag.
* **Other players:** their account ids are never written to the PGN or the tables.

### Phase 2: analysis

```
julia --project=analysis analysis/scripts/analyze.jl --nodes 100000 --engines 4
```

Outputs go to `data/analysis/`. `games` and `moves` are written as `.csv` and `.arrow`; the
summaries are `.csv`:

| file | contents |
|---|---|
| `games` | one row per game: result, colour, opening (ECO), ACPL overall and by phase, error counts |
| `moves` | one row per ply: SAN, phase, eval before/after (white POV), centipawn loss, judgement, engine best move |
| `summary_by_phase.csv` | ACPL and inaccuracy/mistake/blunder rates per 100 moves, you vs. opponents |
| `results_by_color.csv`, `results_by_opening*.csv`, `results_by_opponent_type.csv` | games, W/D/L, score %, mean ACPL |
| `trend.csv` | per month (or per 20 games when there are no timestamps) |
| `results_by_bot_level.csv` | per bot family and level: W/D/L, score %, your ACPL and the bot's measured ACPL |
| `plots/*.png` | ACPL trend, ACPL by phase, error rates, results by colour, by opening and by bot level |

Definitions:

* **Evals:** capped at ±1000 cp; mates count as ±1000.
* **ACPL:** mean of max(0, eval before − eval after) from the mover's point of view, over all of
  that side's moves.
* **Judgements:** inaccuracy, mistake or blunder when the mover's winning chances
  (lichess formula) drop by ≥ 0.1, ≥ 0.2 or ≥ 0.3.
* **Phases:** a simplified version of lichess's divider. The middlegame starts once
  majors+minors ≤ 10, either back rank has fewer than 4 pieces, or after move 15. The endgame
  starts once majors+minors ≤ 6.
* **Bot levels:** Duolingo gives bots no rating, so the family and level are read from the bot's model id
  (`bot_levels` in `config/duolingo.json`, e.g. `stockfish-difficulty-5` → Stockfish difficulty 5). Levels
  compare only within a family. The bot's measured ACPL is the common yardstick. Levels with fewer than
  3 games are folded into one bar per family in the plot.
* **Openings:** named from the [lichess opening table](https://github.com/lichess-org/chess-openings)
  (CC0, vendored in `analysis/data/openings.tsv`, rebuilt with `exporter/tools/build_openings.py`).

### Insights notebook

`notebooks/insights.ipynb` turns the analysis tables into a detailed review: how your games are decided, where your
points went, missed mates and stalemates, what your blunders allowed, missed captures, openings, thinking time,
progress by month (and against the same kind of bot, so that changing opponents do not count as progress) and bot
levels. It ends with a prioritised list of areas for improvement and practice suggestions.
All findings are computed when it runs, and positions are drawn as boards with your move and Stockfish's.

```
pip install -r requirements-notebook.txt   # pandas, matplotlib, Jupyter kernel (pinned)
```

Run the analysis first, then open the notebook in VS Code or Jupyter and run all cells. It is committed without
outputs, because a run shows your own games: keep executed copies under `data/` (git-ignored).

### Practice and review page

```
python exporter/cli.py page             # after the analysis; writes data/chess.html
```

Open `data/chess.html` in a browser. It is a single file that needs no server and no network.

**Train** asks the puzzles described below on a board (drag, click or keyboard). A puzzle solved at the first try
comes back after 1, 3, 7, 16, 35 and then 90 days; a missed one comes back in ten minutes. Every winning move is
accepted, not only Stockfish's favourite. Progress is kept in that browser's local storage, so rebuilding the page with
new games keeps it, but clearing the browser's site data erases it.

**Games** lists every game. Open one to step through it (buttons, arrow keys, the move list or the graph), with
Stockfish's evaluation from your side, your winning chances over the game, your costliest moves and the better move
as an arrow. A solved puzzle links to its place in the game.

### Puzzles from your own games

```
python exporter/cli.py puzzles          # after the analysis; writes data/puzzles/*.pgn
```

Each puzzle is a position where you missed something, and asks for one move:

| file | position |
|---|---|
| `mate-in-1-NN.pgn` | you had a checkmate and played something else |
| `avoid-stalemate-NN.pgn` | you were winning (+3 or better) and stalemated the opponent |
| `missed-capture-NN.pgn` | the best move took a piece, you captured nothing, and it cost at least 2 pawns |

To practise on lichess, create a [study](https://lichess.org/study), add a chapter from the **PGN** tab, choose one
file and set the analysis mode to **Interactive lesson**. Each puzzle becomes a chapter; files hold at most 64, the
limit of a study. The puzzles never contain your username, match ids or other players' names, but they do contain
dates and positions from your games, so choose the study's visibility accordingly.

* **One clear answer:** every checkmate is accepted. Captures are searched again with Stockfish (200k nodes, two best
  moves) and kept only if the best move beats the second by ≥ 0.2 in winning chances. Checks are cached in
  `data/cache/puzzle_checks.json`; `--no-engine` skips captures. Stalemate puzzles can have other winning moves, and
  say so.
* **Variety:** one puzzle per game and theme (`--per-game N` for more), newest first, never the same position twice.
* Rerunning replaces the numbered files.

**Reproducibility:**

* Every position is searched separately with `Threads=1`, a fixed `--nodes`/`--depth`, and a
  cleared hash, from its FEN without move counters. The result depends only on the engine
  build, the limit and the position, so parallel engines and the cache are safe.
* The trade-off is that repetitions and the 50-move counter are not seen by the engine.
* Evals are cached in `data/cache/`, one file per engine version, limit and hash size. Rerunning
  only evaluates new positions, and changing Stockfish versions never mixes numbers.

### Tests

GitHub runs both suites on every push and pull request (`.github/workflows/tests.yml`). Locally:

```
python -m pytest exporter                           # exporter: client, export, schema, PGN, outcome mapping, puzzles, page, extension
julia --project=analysis -e "using Pkg; Pkg.test()" # analysis; set STOCKFISH_PATH to include the real-engine test
```

The page and the extension's scripts are tested in headless Chrome, Chromium or Edge with a temporary profile; those tests are skipped when none is
installed (set `BROWSER_PATH` to point to one). The tests use only synthetic fixtures (`testdata/`, regenerated by `exporter/tools/make_testdata.py`)
and a fake UCI engine; no network access is needed.

## Credits

This project uses [chess.js](https://github.com/jhlywa/chess.js) for chess move validation and UCI to SAN conversion.
The export/analysis pipeline uses [python-chess](https://github.com/niklasf/python-chess) (GPL-3.0),
[Chess.jl](https://github.com/romstad/Chess.jl) (MIT), [Stockfish](https://stockfishchess.org/) (GPL-3.0, not bundled)
and the [lichess chess-openings](https://github.com/lichess-org/chess-openings) table (CC0-1.0).

## Status

MVP complete.
Tested with Firefox and Chromium Based Browsers.

## Disclaimer

This project is an independent browser extension and is not affiliated with or endorsed by Duolingo.

The extension interacts with data exposed by Duolingo Chess through the browser. Changes to Duolingo's website or internal APIs may cause the extension to stop working.

## License

This project is licensed under the MIT License. See the LICENSE file for details.
