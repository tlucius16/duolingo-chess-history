# Duolingo Chess History

Get your Duolingo Chess games out, and learn from them.

- **[Browser extension](#browser-extension):** export or copy any game from your match history as PGN.
- **[Bulk export](#phase-1-export):** download every game at once.
- **[Analysis](#phase-2-analysis):** Stockfish on every position, a [label for every move](#move-labels) from brilliant
  to blunder, openings, bot levels and trends.
- **[Notebooks](#notebooks):** what you do well, what goes wrong, and what to work on.
- **[Practice and review page](#practice-and-review-page):** puzzles from your own mistakes, and every game to step
  through and try other moves in.

The extension works on its own. The rest runs on your computer, and your games stay there.

<p align="center">
    <img src="docs/train.png" alt="The practice page: a board with a position from a game, the question to find a safe move, and a table of puzzle themes" width="700">
</p>
<p align="center">
    <img src="docs/game.png" alt="The game review: the board with Stockfish's better move as an arrow, an evaluation bar, the chance to win, a graph of winning chances, the costliest moves and the move list" width="700">
</p>

The screenshots show made-up games from the test data.

This is a fork of [JohnVitor-Dev/duolingo-chess-history](https://github.com/JohnVitor-Dev/duolingo-chess-history),
the original browser extension by John Vitor. The fork adds everything that runs outside the browser, and makes the
extension find games by their match id.

## Browser extension

<p align="center">
    <img src="duolingo-chess-history.png" alt="Export PGN and Copy PGN buttons next to the games in Duolingo's match history" width="450">
</p>

- Export individual games as `.pgn`
- Copy games directly as PGN
- Converts Duolingo's UCI move history to standard chess notation
- Works directly from the Duolingo Chess match history
- Finds each game by its match id, and shows no button when it cannot tell which game a row is
- Adds the date and time of the game (UTC)
- Supports Firefox and Chromium-based browsers

### Install in Firefox

1. Clone the repository:
    ```
    git clone https://github.com/tlucius16/duolingo-chess-history.git
    ```
2. Open Firefox and go to: `about:debugging#/runtime/this-firefox`.
3. Click Load Temporary Add-on...
4. Select the `manifest.json` file from the cloned repository.
5. Open https://www.duolingo.com/chess-matches.
6. The **Export PGN** and **Copy PGN** buttons will appear on your games.

> Firefox loads the extension temporarily and removes it when it restarts. It does not support loading unpacked
> extensions permanently.

### Install in Chrome, Edge or Opera

1. Clone the repository:
    ```
    git clone https://github.com/tlucius16/duolingo-chess-history.git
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

Separate from the extension: export every match at once, analyse them with Stockfish, and practise on your own
mistakes. You need Python 3.14, [Julia](https://julialang.org/downloads/) 1.12 and
[Stockfish](https://stockfishchess.org/download/).

```
exporter/   Python: download raw match JSON, check the schema, write games.pgn
analysis/   Julia: replay moves, Stockfish evals (cached), metrics, tables, plots
config/duolingo.json   how Duolingo's fields are interpreted (shared by both)
web/        the practice and review page (HTML, CSS and JavaScript)
notebooks/  a detailed review of your play
data/       everything downloaded or computed (git-ignored)
```

### Setup

```
python -m venv .venv && .venv\Scripts\activate      # or: source .venv/bin/activate
pip install -r requirements.txt                      # requirements-dev.txt adds pytest
julia --project=analysis -e "using Pkg; Pkg.instantiate()"
```

Then copy `.env.example` to `.env` (git-ignored) and fill in:

| setting | value |
|---|---|
| `DUOLINGO_JWT` | the `jwt_token` cookie from a signed-in duolingo.com tab; `.env.example` says where to find it |
| `STOCKFISH_PATH` | the Stockfish program, if it is not on your `PATH` |
| `DUOLINGO_USERNAME` | optional: your name in the PGN |
| `DUOLINGO_USER_ID` | optional: otherwise read from the token |

**The token acts like your password.** Keep it in `.env` and never share it. You can also set these as environment
variables. The analysis reads only `STOCKFISH_PATH` from `.env`.

Now run the `update` command below, and open `data/chess.html` in your browser. The first run takes a while: it
downloads about one game per second, then Stockfish looks at every position.

### After playing: update everything

```
python exporter/cli.py update
```

This downloads new games, rewrites the PGN, runs the analysis if there are new games, rebuilds the puzzles and the
practice page (all described below), and prints what changed since last time. Downloads and evaluations are cached,
so later runs only spend time on new games. `--offline` skips the download; `--force` reruns the analysis, for example after a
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
| `games` | one row per game: result, colour, opening (ECO), ACPL and accuracy overall and by phase, and how many moves got each label, for you (`player_…`) and your opponent (`opponent_…`) |
| `moves` | one row per ply: SAN, phase, eval before/after (white POV), centipawn loss, expected points lost, rating, label, engine best move, and how much worse the second-best move was |
| `summary_by_phase.csv` | ACPL and the rate of each label per 100 moves, you vs. opponents |
| `results_by_color.csv`, `results_by_opening*.csv`, `results_by_opponent_type.csv` | games, W/D/L, score %, mean ACPL and accuracy |
| `trend.csv` | the same rates per month (or per 20 games when there are no timestamps) |
| `results_by_bot_level.csv` | per bot family and level: W/D/L, score %, ACPL and accuracy, yours and the bot's |
| `analysis.json` | the engine and the search limits behind the tables |
| `plots/*.png` | ACPL trend, ACPL by phase, error rates, results by colour, by opening and by bot level |

Definitions:

* **Evals:** capped at ±1000 cp; mates count as ±1000.
* **ACPL:** mean of max(0, eval before − eval after) from the mover's point of view, over all of
  that side's moves.
* **Accuracy:** 0 to 100 per game, with lichess's formula
  ([source](https://github.com/lichess-org/lila/blob/master/modules/analyse/src/main/AccuracyPercent.scala)). Each move
  is rated by the winning chances it gave away; the game's accuracy is the average of a mean that weighs the sharp parts
  more and a harmonic mean that lets single bad moves count. It is not Chess.com's accuracy, and it differs a little
  from lichess's own number for the same game because the searches differ. In a decided position hardly any move costs
  winning chances, so late phases score high for both sides: compare a phase with the opponents, not with another phase.
* **Expected points:** 1 is a certain win, 0.5 even and 0 a certain loss, from the evaluation with lichess's formula.
  What a move loses of them decides its [label](#move-labels).
* **Phases:** a simplified version of lichess's divider. The middlegame starts once
  majors+minors ≤ 10, either back rank has fewer than 4 pieces, or after move 15. The endgame
  starts once majors+minors ≤ 6.
* **Bot levels:** Duolingo gives bots no rating, so the family and level are read from the bot's model id
  (`bot_levels` in `config/duolingo.json`, e.g. `stockfish-difficulty-5` → Stockfish difficulty 5). Levels
  compare only within a family. The bot's measured accuracy and ACPL are listed too, but they depend on the positions
  as well; for how strong each kind is, `notebooks/improvements.ipynb` uses your results. Levels with fewer than
  3 games are folded into one bar per family in the plot.
* **Openings:** named from the [lichess opening table](https://github.com/lichess-org/chess-openings)
  (CC0, vendored in `analysis/data/openings.tsv`, rebuilt with `exporter/tools/build_openings.py`).

#### Move labels

Every move of both sides gets one label, modelled on
[Chess.com's move classification](https://support.chess.com/en/articles/8572705-how-are-moves-classified-what-is-a-blunder-or-brilliant-etc).
It depends on the expected points the move lost:

| label | expected points lost |
|---|---|
| ★ Best | none, or Stockfish's first choice |
| ✓ Excellent | less than 0.02 |
| • Good | 0.02 to 0.05 |
| ?! Inaccuracy | 0.05 to 0.10 |
| ? Mistake | 0.10 to 0.20 |
| ?? Blunder | 0.20 or more |

A special label replaces it when one fits. If several do, the first in this table wins:

| label | when |
|---|---|
| □ Forced | it was the only legal move |
| ≡ Book | the game is still on the way to a named opening, and the move is not a mistake |
| !! Brilliant | a best or excellent move that offers a piece by choice (at least 2 pawns more than it takes), leaves an even position or better, and was not needed to be completely winning |
| ! Great | the best move when every other move loses at least 0.10, and not an easy find: getting out of check, promoting, taking back, taking something for free and moving an attacked piece away do not count |
| × Miss | the opponent's mistake made the position winning and this move gives that back, or a mate in 1 is let go |
| !? Tricky | a good move or an inaccuracy after which the opponent has only one good answer, and not an easy one |

The limits in the first table are Chess.com's. It describes the special labels in words only, so the rules for those are
this project's own, and its formula for expected points is not public: the same move can get another label there. All
limits are in `config/move_labels.json`. After changing them, run `python exporter/cli.py update --force`; the engine
results are cached, so this takes about a minute.

Great and tricky need the two best moves of every position. The first run searches for them once more (200k nodes each,
about ten minutes for 300 games on 8 engines); later runs only look at new games.

**Reproducibility:**

* Every position is searched separately with `Threads=1`, a fixed `--nodes`/`--depth`, and a
  cleared hash, from its FEN without move counters. The result depends only on the engine
  build, the limit and the position, so parallel engines and the cache are safe.
* The trade-off is that repetitions and the 50-move counter are not seen by the engine.
* Evals are cached in `data/cache/`, one file per engine version, limit and hash size. Rerunning
  only evaluates new positions, and changing Stockfish versions never mixes numbers.

### Notebooks

Three notebooks turn the analysis tables into a review of your games:

| notebook | what is in it |
|---|---|
| `notebooks/strengths.ipynb` | your accuracy, what you do better than your opponents, your brilliant and great moves, openings and bots that suit you |
| `notebooks/weaknesses.ipynb` | where your points went, what your misses, mistakes and blunders allowed and why they happened, missed mates, stalemates, thinking time |
| `notebooks/improvements.ipynb` | the habit to change first, what to work on, a weekly plan, targets from your own best month of late, your estimated rating and that of the bots, and progress against the same kind of bot |

No number is typed into them: the text is written from your data when they run, thresholds are in `config/insights.json`
and `config/move_labels.json`, and the measurements and charts in `notebooks/chess_insights.py`. A difference counts
as a strength or a weakness only when it is too steady to be luck.

Every miss, mistake and blunder gets one reason: an overlooked threat, a move into an attack, a miscounted exchange,
something left unguarded, a fork or pin, a missed chance and so on. A threat counts as overlooked when Stockfish's reply
would also have worked had you passed, and a better move would have dealt with it. The rules are in
`notebooks/positions.py`; what they cannot explain is listed as "Other".

The rating estimate uses only games against people, because Duolingo gives its bots no rating. It is the Elo rating that
makes your latest results most likely, with the range of ratings that also fit them, next to the number Duolingo shows
(`notebooks/rating.py`). It is on Duolingo's scale and cannot be compared with chess.com or lichess.

The bots' ratings are estimated the same way, from your results against them with your own rating as the yardstick. They
are rough: the ranges are wide, and an error in your rating shifts all of them. The bots' accuracy is listed next to
them but not used, because it depends on the positions as much as on the player.

```
pip install -r requirements-notebook.txt   # pandas, matplotlib, Jupyter kernel (pinned)
```

Run the analysis first, then open a notebook in VS Code or Jupyter and run all cells. They are committed without
outputs, because a run shows your own games: keep executed copies under `data/` (git-ignored).

### Practice and review page

```
python exporter/cli.py page             # after the analysis; writes data/chess.html
```

Open `data/chess.html` in a browser. It is a single file that needs no server and no network.

**Train** asks the [puzzles](#puzzles-from-your-own-games) described below on a board (drag, click or keyboard). A
puzzle solved at the first try comes back after 1, 3, 7, 16, 35 and then 90 days; a missed one comes back in ten
minutes. Above each puzzle you see whether it is new or a review, and how it went the last time. After two reviews comes
a new puzzle, no two sessions begin alike, and puzzles from the same game are kept apart. Of two positions only one move
apart, just one is asked. In the table, a puzzle is *solved* once you got it right at the first try, and *learned* after four times in a
row, which takes about ten days. Other good moves are accepted too, not only Stockfish's favourite. **Hint** circles the piece to move, and
counts as a miss. After the answer the board stays open: move the pieces of either side, take moves back, and compare
your move from the game with the solution.

Every answer is explained: which threat the move deals with, what it takes and what that exchange is worth, what it
attacks (forks, pins, threatened mates), or why the king has no way out. Orange arrows show what the move attacks, and
**Take back** shows in red what the opponent was threatening. These reasons are read from the board by simple rules
(`web/explain.js`).

**What follows** then shows the moves that Stockfish expects after the answer, up to where the point of it is on the
board, and what they win or lose in points. Your move from the game gets the same, so you see how it would have been
punished. Click a move to see its position, or go through them with **Next move** (or the right arrow key).

An "Avoid the blunder" puzzle first asks for the danger: click the piece you would lose if you did nothing, or say that
nothing is threatened. This is practice for the eye and does not change how the puzzle counts. It can be skipped, or
turned off in the box with the table.

Progress is kept in that browser's local storage. Rebuilding the page with new games keeps it, but clearing the
browser's site data erases it. **Save progress** downloads it as a file, and **Load progress** reads it back, also in
another browser or on another computer. Loading adds to what is there: for each puzzle, the record with more tries
stays.

**Play** is for playing on against a small chess program that is part of the page (`web/engine.js`), so it needs no
Stockfish and no network. *Finish what you started* lists the games in which you had a winning position (5 pawns ahead or
a forced mate) and did not win, to take over where you last had one. A win counts as *won* there if you needed no help:
no move taken back, no threat shown, no warning followed. You can also start a new game, or play on from any position:
**Play it out** in the trainer and **Play from here** in a game.

* **Levels:** Easy overlooks a lot, Normal is careless now and then, Strong searches two moves ahead for each side (more
  in endgames). All are far weaker than Stockfish, so winning against them does not prove that a move was good.
* **What is threatened?** shows what the computer could take, with red arrows. *Take back* (or the left arrow key) returns
  to your last decision.
* **Warn me before I give something away** speaks up before a move that hangs a piece, allows a checkmate in one move or
  ends a won game in stalemate, unless every other move is as bad. It only sees one exchange ahead, and it can be turned
  off.

**Games** shows your [accuracy](#phase-2-analysis) next to your opponents' and how it developed, and lists every game
with the number of your moves per [label](#move-labels). Open one to step through it (buttons, arrow keys, the move list
or the graph), with your winning chances over the game and your costliest moves. A solved puzzle links to its place in
the game.

* **The bars:** beside the board Stockfish's evaluation in pawns (full from 5 pawns on; `M3` is a mate in three), and
  below it your chance to win in percent. That comes from the evaluation with lichess's formula, where a draw counts as
  half a win. It describes evenly matched players who know what they are doing, not the bot in front of you.
* **The arrows:** blue is the move Stockfish preferred, shown for every move that was not its first choice (except book,
  forced and great ones). Red is the best reply to an inaccuracy or worse, whether or not it was found: a move is rated
  by what it allows, not by what happened next.
* **Trying things out:** play any move on the board, for either side, or click a suggested move in the text. *Take back*
  or the left arrow key undoes it, *Back to the game* or Escape returns. Moves that leave the game have an evaluation
  only where the analysis knows the position, which includes the one after Stockfish's choice.
* **Why …?** below a move that could have been better gives the reasons for Stockfish's choice and the moves that follow
  it, like the trainer does. *Next move* plays them on the board.
* **Find better moves** asks for a better move in each of the costliest moments, without showing the answer.
* **Flip** (or F) turns the board. The right mouse button draws arrows and circles; a click clears them.

<p align="center">
    <img src="docs/games.png" alt="Accuracy of both sides with a graph over time, and the list of games: result, opponent, opening, accuracy, and how many moves were brilliant, great, best and so on, down to blunders" width="900">
</p>

### Puzzles from your own games

Each puzzle is a position where you missed something, and asks for one move:

| theme | position | page | lichess |
|---|---|---|---|
| Mate in 1 | you had a checkmate and played something else | yes | `mate-in-1-NN.pgn` |
| Mate in 2 | you could force checkmate in two moves and let it go | yes | |
| Avoid stalemate | you were winning (+3 or better) and stalemated the opponent | yes | `avoid-stalemate-NN.pgn` |
| Missed capture | the best move took a piece, you captured nothing, and it cost at least 2 pawns | yes | `missed-capture-NN.pgn` |
| Avoid the blunder | your move lost a piece or allowed a forced mate; find a safe one | yes | |

The page has all of them. Lichess accepts only one answer per position, so only the themes that suit it are written as
files:

```
python exporter/cli.py puzzles          # after the analysis; writes data/puzzles/*.pgn
```

To practise there, create a [study](https://lichess.org/study), add a chapter from the **PGN** tab, choose one
file and set the analysis mode to **Interactive lesson**. Each puzzle becomes a chapter; files hold at most 64, the
limit of a study. The puzzles never contain your username, match ids or other players' names, but they do contain
dates and positions from your games, so choose the study's visibility accordingly.

How good answers are kept from being called wrong:

* **Mates:** every checkmate is accepted, and every first move that forces mate in two. Mates in two are proved by
  trying every defence, without an engine.
* **Captures:** searched again with Stockfish (200k nodes, two best moves) and kept only if the best move beats the
  second by ≥ 0.2 in winning chances.
* **Blunders:** the two costliest of each game are searched again with every legal move (1M nodes). Every move that
  loses less than 0.2 in winning chances is accepted, and the puzzle is kept only if at most half of the moves are safe.
* **Stalemates:** there can be other winning moves. The page accepts them; the lichess files say so.

These checks take a few minutes the first time. They are cached in `data/cache/puzzle_checks.json`, so later only new
games are checked. `--no-engine` skips the captures and blunders.

There is one puzzle per game and theme (`--per-game N` for more), newest first, and never the same position twice.
Rerunning replaces the numbered files.

### Tests

GitHub runs both suites on every push and pull request (`.github/workflows/tests.yml`). Locally:

```
python -m pytest exporter                           # exporter: client, export, schema, PGN, outcome mapping, puzzles, page, extension, notebooks
julia --project=analysis -e "using Pkg; Pkg.test()" # analysis; set STOCKFISH_PATH to include the real-engine test
```

The page and the extension's scripts are tested in headless Chrome, Chromium or Edge with a temporary profile; those tests are skipped when none is
installed (set `BROWSER_PATH` to point to one). The tests use only synthetic fixtures (`testdata/`, regenerated by `exporter/tools/make_testdata.py`)
and a fake UCI engine; no network access is needed. The notebooks run on `testdata/analysis/`, the tables of those
synthetic games (rebuild them with `analyze.jl --data-dir testdata --no-plots`); that test is skipped without the
packages in `requirements-notebook.txt`.

## Credits

The browser extension was created by [John Vitor](https://github.com/JohnVitor-Dev).

This project uses [chess.js](https://github.com/jhlywa/chess.js) for chess move validation and UCI to SAN conversion.
The export/analysis pipeline uses [python-chess](https://github.com/niklasf/python-chess) (GPL-3.0),
[Chess.jl](https://github.com/romstad/Chess.jl) (MIT), [Stockfish](https://stockfishchess.org/) (GPL-3.0, not bundled)
and the [lichess chess-openings](https://github.com/lichess-org/chess-openings) table (CC0-1.0).

## Status

The original extension was tested with Firefox and Chromium-based browsers. This fork's changes to it are tested
automatically against a simulated match history, and were checked on Duolingo's own page in Edge in December 2026
(games against bots; not yet in Firefox).

## Disclaimer

This is an independent project and is not affiliated with or endorsed by Duolingo.

The extension and the exporter use data that Duolingo Chess sends to your browser. Changes to Duolingo's website or internal APIs may cause them to stop working.

## License

This project is licensed under the MIT License. See the LICENSE file for details.
