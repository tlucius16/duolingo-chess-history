"""What the three notebooks share: loading the tables, the measurements and the charts.

The notebooks hold the story; everything with a number in it is here or in
config/insights.json (thresholds) and config/move_labels.json (move labels).
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import chess
import chess.pgn
import chess.svg
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from IPython.display import HTML, Markdown, display

import rating
from positions import CAUSES, MATE, PIECE_VALUE, board_at, captured, material_won, moving_piece, was_threatened, why_costly

REPO = Path(__file__).resolve().parents[1]

# You in blue, opponents and context in gray, results win/draw/loss: the same colours as the analysis plots.
YOU, CONTEXT, BAD = "#257de0", "#c2c2c2", "#ec4647"
THREAT = "#f0a500"
RESULT_COLORS = {"win": YOU, "draw": CONTEXT, "loss": BAD}
RESULT_WORDS = {"win": "won", "draw": "drew", "loss": "lost"}
GROUPS = {"strong": ("Strong", YOU, "white"), "solid": ("Solid", CONTEXT, "#191919"),
          "weak": ("Inaccurate", "#f4b4b4", "#191919"), "costly": ("Costly", BAD, "white")}
INK, INK_2, GRID = "#191919", "#666666", "#e7e7e7"
plt.rcParams.update({
    "figure.dpi": 110, "figure.figsize": (9, 3.8), "font.size": 10,
    "axes.edgecolor": CONTEXT, "axes.labelcolor": INK_2, "axes.titlecolor": INK,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "xtick.color": INK_2, "ytick.color": INK_2, "legend.frameon": False,
})

PHASES = ("opening", "middlegame", "endgame")
ERRORS = ("mistake", "blunder")


# --------------------------------------------------------------------------
# Words and numbers
# --------------------------------------------------------------------------


def md(text: str) -> None:
    display(Markdown(text))


def pct(x) -> str:
    return "n/a" if x is None or pd.isna(x) else f"{100 * x:.0f}%"


def num(x, digits: int = 1) -> str:
    return "n/a" if x is None or pd.isna(x) else f"{x:,.{digits}f}"


def whole(x) -> str:
    return num(x, 0)


def signed(x, digits: int = 1) -> str:
    return "n/a" if x is None or pd.isna(x) else f"{x:+.{digits}f}".replace("-", "−")


def count(n: int, thing: str, plural: str = "") -> str:
    return f"{n:,} {thing if n == 1 else plural or thing + 's'}"


def listing(items) -> str:
    """a, b and c"""
    items = [str(i) for i in items]
    return " and ".join(filter(None, [", ".join(items[:-1]), *items[-1:]]))


def bullets(lines) -> None:
    md("\n".join(f"* {line}" for line in lines))


def table(df: pd.DataFrame, digits: int = 1) -> None:
    """A DataFrame as a Markdown table (no extra dependencies)."""
    if df.empty:
        md("*Nothing to show yet.*")
        return

    def cell(v):
        if isinstance(v, (float, np.floating)):
            return "–" if math.isnan(v) else num(v, digits)
        return str(v)

    align = ["---" if df[c].dtype == object or pd.api.types.is_string_dtype(df[c]) else "---:" for c in df.columns]
    lines = ["| " + " | ".join([df.index.name or "", *map(str, df.columns)]) + " |", "|" + "|".join(["---", *align]) + "|"]
    lines += ["| " + " | ".join([str(i), *map(cell, row)]) + " |" for i, row in zip(df.index, df.itertuples(index=False))]
    md("\n".join(lines))


# --------------------------------------------------------------------------
# Chess helpers
# --------------------------------------------------------------------------


def san(epd: str, uci) -> str:
    return board_at(epd).san(chess.Move.from_uci(uci)) if isinstance(uci, str) else "?"


def best_move_wins(epd: str, uci) -> int:
    return material_won(board_at(epd), chess.Move.from_uci(uci)) if isinstance(uci, str) else 0


def diagram(row, size: int, reply: bool = False) -> str:
    """The position before a move. Blue arrow: Stockfish's choice. Red arrow: a worse move that was played. Yellow arrow: the reply."""
    arrows = []
    if isinstance(row.best_move, str):
        best = chess.Move.from_uci(row.best_move)
        arrows.append(chess.pgn.Arrow(best.from_square, best.to_square, color="blue"))
    played = chess.Move.from_uci(row.uci)
    if row.uci != row.best_move:
        arrows.append(chess.pgn.Arrow(played.from_square, played.to_square, color="red"))
    if reply and row.reply is not None:
        arrows.append(chess.pgn.Arrow(row.reply.from_square, row.reply.to_square, color="yellow"))
    side = chess.WHITE if row.player_color == "white" else chess.BLACK
    return chess.svg.board(board_at(row.epd_before), arrows=arrows, orientation=side, size=size,
                           colors={"arrow blue": YOU + "c0", "arrow red": BAD + "c0", "arrow yellow": THREAT + "e0"})


def with_a_choice(moves: pd.DataFrame) -> pd.DataFrame:
    """Leaves out forced moves: they cannot go wrong, and one side can have many more of them."""
    return moves[moves.label != "forced"]


@dataclass
class Skill:
    title: str
    about: str
    chances: pd.Series          # which moves (or games) were a chance to show it,
    done: pd.Series             # and in which of those it was done
    advice: str = ""


# --------------------------------------------------------------------------
# The data
# --------------------------------------------------------------------------


@dataclass
class Data:
    games: pd.DataFrame
    moves: pd.DataFrame
    by_level: pd.DataFrame
    labels: pd.DataFrame        # one row per label: title, symbol, group, about
    rules: dict
    settings: dict
    analysis: dict              # engine and search limits
    puzzles: dict[str, int] = field(default_factory=dict)       # how many the trainer has, by theme
    shown: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))       # Duolingo's own rating of you, by date

    @property
    def mine(self) -> pd.DataFrame:
        return self.moves[self.moves.is_player]

    @property
    def theirs(self) -> pd.DataFrame:
        return self.moves[~self.moves.is_player]

    # ---- overview --------------------------------------------------------

    def introduction(self) -> str:
        g = self.games
        dates = g.timestamp.dropna()
        when = f" from {dates.min():%d %b %Y} to {dates.max():%d %b %Y}" if len(dates) else ""
        bots = int((g.opponent_type == "bot").sum())
        return (f"**{count(len(g), 'game')}**{when}: {bots} against bots, {len(g) - bots} against people. "
                f"{count(len(self.mine), 'move')} of yours, evaluated by {self.analysis['engine']}.")

    def snapshot(self) -> pd.DataFrame:
        def row(g, m):
            result, chosen = g.player_result.value_counts(), with_a_choice(m).group
            return {"games": len(g), "won": result.get("win", 0), "drawn": result.get("draw", 0),
                    "lost": result.get("loss", 0), "score": pct(g.player_score.mean()),
                    "accuracy": num(g.player_accuracy.mean()), "average loss (centipawns)": whole(m.cpl.mean()),
                    "strong moves": pct((chosen == "strong").mean()), "costly moves": pct((chosen == "costly").mean())}

        colours = {f"as {c.capitalize()}": row(self.games[self.games.player_color == c], self.mine[self.mine.player_color == c])
                   for c in ("white", "black")}
        t = pd.DataFrame({**colours, "all games": row(self.games, self.mine)}).T
        theirs = {**dict.fromkeys(t.columns, ""), **{k: v for k, v in row(self.games, self.theirs).items() if "moves" in k or "loss" in k},
                  "accuracy": num(self.games.opponent_accuracy.mean())}
        t.loc["your opponents"] = theirs
        return t

    def accuracy(self) -> pd.DataFrame:
        """Average accuracy per game, yours and your opponents', by result and by phase."""
        g, cells = self.games, {}
        for result, word in RESULT_WORDS.items():
            cells[f"games you {word}"] = (g[g.player_result == result], "")
        for phase in PHASES:
            cells[f"{phase}s"] = (g[g[[f"player_accuracy_{phase}", f"opponent_accuracy_{phase}"]].notna().any(axis=1)], f"_{phase}")
        t = pd.DataFrame({name: {"games": len(among), "you": among[f"player_accuracy{part}"].mean(), "opponents": among[f"opponent_accuracy{part}"].mean()}
                          for name, (among, part) in {"all games": (g, ""), **cells}.items() if len(among)}).T
        t["games"] = t.games.astype(int)
        t.index.name = "accuracy"
        return t

    def label_table(self, group: str | None = None) -> pd.DataFrame:
        """How often each label was given, for you and for your opponents."""
        rows = {}
        for label in self.labels.itertuples():
            if group in (None, label.group):
                yours, others = (self.mine.label == label.Index), (self.theirs.label == label.Index)
                rows[f"{label.symbol} {label.title}"] = {
                    "what it means": label.about, "your moves": int(yours.sum()),
                    "you, per 100 moves": 100 * yours.mean(), "opponents, per 100 moves": 100 * others.mean()}
        t = pd.DataFrame(rows).T.infer_objects()
        t.index.name = "label"
        return t

    def labels_per_game(self) -> pd.DataFrame:
        """Every game with the number of your moves per label, newest first."""
        t = self.games.sort_values("sequence", ascending=False)
        out = pd.DataFrame({"result": t.player_result, "you": t.player_color, "opponent": t.opponent_label, "opening": t.opening,
                            **{label.title: t[f"player_{label.Index}"] for label in self.labels.itertuples()}})
        out.index = pd.Index(t.timestamp.dt.strftime("%Y-%m-%d").fillna("undated"), name="date")
        return out

    # ---- skills: you against your opponents in the same games ------------

    @cached_property
    def skills(self) -> pd.DataFrame:
        """How often you and your opponents did the right thing when there was a chance to.

        The range holds the difference in the given share of samples when the
        games are drawn again at random. Only a range without zero counts as a
        strength or a weakness. Forced moves are left out.
        """
        m = with_a_choice(self.moves)
        costly = m.group == "costly"
        gap, winning = self.rules["special"]["great"]["min_gap"], self.settings["position"]["winning_cp"]
        mate_in = self.settings["position"]["short_mate"]
        piece = self.settings["pieces"]["free_piece_value"]
        keeps_mate = m.san.str.endswith("#") | (m.next_own_mate < 0)
        found = [
            *(Skill(f"Careful play in the {phase}", "moves that were not a miss, a mistake or a blunder", m.phase == phase, ~costly)
              for phase in PHASES),
            Skill("Precise moves", "moves out of the opening book that were best or nearly best", m.label != "book", m.group == "strong"),
            Skill("Finding the one good move", "positions where any other move was a mistake", m.second_gap >= gap, m.uci == m.best_move),
            Skill("Punishing errors", "replies to a mistake or blunder that did not give the chance back",
                  m.previous_rating.isin(ERRORS), ~costly),
            Skill("Taking free pieces", "chances to win a piece by capturing, taken",
                  (m.second_gap >= gap) & (m.best_takes >= piece), m.uci == m.best_move),
            Skill("Keeping pieces safe", "moves that did not leave a piece to be taken for free", m.uci != "",
                  ~(costly & (m.next_best_takes >= piece))),
            Skill("Staying calm after an error", "moves right after an own costly move that were not costly too",
                  m.own_previous_group == "costly", ~costly),
            Skill("Mate in one", "chances to give mate at once, taken", m.own_mate == 1, m.san.str.endswith("#")),
            Skill("Short forced mates", f"forced mates in 2 to {mate_in} moves that were not let go",
                  m.own_mate.between(2, mate_in), keeps_mate),
        ]
        sides = self.sides
        by_game = [("Winning won games", f"games won after being {self._pawns(winning)} pawns or more ahead", sides.peak >= winning, sides.won)]

        rows, tallies = [], []
        ids = self.games.match_id
        for s in found:
            part = m[s.chances.fillna(False).astype(bool)]
            tally = s.done[part.index].astype(float).groupby([part.match_id, part.is_player]).agg(["sum", "size"]).unstack(fill_value=0)
            rows.append((s.title, s.about))
            tallies.append([tally.get((k, side), pd.Series(dtype=float)).reindex(ids, fill_value=0).to_numpy(float)
                            for side in (True, False) for k in ("sum", "size")])
        for title, about, chances, done in by_game:
            rows.append((title, about))
            tallies.append([(chances & (done if k else True)).xs(side, level="is_player").reindex(ids, fill_value=False).to_numpy(float)
                            for side in (True, False) for k in (True, False)])

        total, yours, others, low, high = self._compare(np.array(tallies))
        t = pd.DataFrame(rows, columns=["skill", "about"]).set_index("skill")
        t = t.assign(you=yours, opponents=others, difference=yours - others, low=low, high=high,
                     your_chances=total[:, 1].astype(int), their_chances=total[:, 3].astype(int))
        enough = t[["your_chances", "their_chances"]].min(axis=1) >= self.settings["samples"]["skill_chances"]
        t["verdict"] = np.select([~enough, t.low > 0, t.high < 0], ["too few chances", "strength", "weakness"], "about even")
        return t.sort_values("difference", ascending=False)

    def _compare(self, counts: np.ndarray):
        """Shares of both sides and the likely range of their difference, when the games are drawn again at random.

        `counts` holds, for every row, (done, chances) of yours and (done, chances) of theirs in every game.
        """
        n = counts.shape[2]
        drawn = self._rng().multinomial(n, np.full(n, 1 / n), size=self.settings["statistics"]["resamples"])
        with np.errstate(divide="ignore", invalid="ignore"):
            total, sums = counts.sum(axis=2), counts @ drawn.T
            yours, others = total[:, 0] / total[:, 1], total[:, 2] / total[:, 3]
            spread = sums[:, 0] / sums[:, 1] - sums[:, 2] / sums[:, 3]
        low, high = (np.nanpercentile(np.nan_to_num(spread, nan=0.0), q, axis=1) for q in self._tails())
        return total, yours, others, low, high

    def skill_table(self, verdict: str) -> pd.DataFrame:
        t = self.skills[self.skills.verdict == verdict]
        t = t if verdict == "strength" else t[::-1]
        out = pd.DataFrame({"measured as": t.about, "you": t.you.map(pct), "opponents": t.opponents.map(pct),
                            "your chances": t.your_chances.map("{:,}".format)})
        out.index.name = "skill"
        return out

    # ---- games: how they went --------------------------------------------

    @cached_property
    def sides(self) -> pd.DataFrame:
        """Best and worst moment of each side in each game, and how it ended for that side."""
        t = self.moves.groupby(["match_id", "is_player"]).own_after.agg(peak="max", low="min")
        result = self.games.set_index("match_id").player_result.reindex(t.index.get_level_values("match_id")).to_numpy()
        player = t.index.get_level_values("is_player")
        return t.assign(won=np.where(player, result == "win", result == "loss"))

    @cached_property
    def course(self) -> pd.DataFrame:
        """One row per game: was it ever winning or losing, and the evaluation after the opening."""
        limit = self.settings["position"]["winning_cp"]
        yours = self.sides.xs(True, level="is_player")[["peak", "low"]]
        g = self.games.set_index("match_id").join(yours)
        g["was_winning"], g["was_losing"] = g.peak >= limit, g.low <= -limit
        after_opening = self.moves[self.moves.ply == 2 * self.settings["position"]["after_opening_move"]]
        g["after_opening"] = after_opening.set_index("match_id").you_after
        first = self.moves[self.moves.ply == 1].set_index("match_id").san
        g["line"] = np.where(g.player_color == "white", "you as White: ", "you as Black: ") + g.opening_family
        g["first_move"] = first
        names = {("win", False): "Won, never in serious trouble", ("win", True): "Won after being lost",
                 ("draw", True): "Drew from a winning position", ("draw", False): "Drew otherwise",
                 ("loss", True): "Lost after being winning", ("loss", False): "Lost, never winning"}
        g["story"] = [names[r, bool(losing if r == "win" else winning)]
                      for r, winning, losing in zip(g.player_result, g.was_winning, g.was_losing)]
        return g

    def stories(self) -> pd.DataFrame:
        order = {"Won, never in serious trouble": "win", "Won after being lost": "win", "Drew from a winning position": "draw",
                 "Drew otherwise": "draw", "Lost after being winning": "loss", "Lost, never winning": "loss"}
        return pd.DataFrame({"games": self.course.story.value_counts().reindex(list(order), fill_value=0),
                             "result": pd.Series(order)}).reindex(list(order))

    # ---- openings and opponents ------------------------------------------

    @cached_property
    def openings(self) -> pd.DataFrame:
        """Your score per opening against your score in all other games with the same colour.

        Clear: fewer than the allowed share of random picks of as many of your
        games with that colour score this far from the average.
        """
        rng, resamples = self._rng(), self.settings["statistics"]["resamples"]
        rows = {}
        for line, g in self.course.groupby("line"):
            if len(g) < self.settings["samples"]["games_per_opening"]:
                continue
            same_colour = self.course[self.course.player_color == g.player_color.iloc[0]]
            rest = same_colour[same_colour.line != line].player_score
            if rest.empty:
                continue
            low, high = np.percentile(rng.choice(same_colour.player_score, (resamples, len(g))).mean(axis=1), self._tails())
            rows[line] = {"games": len(g), "score": g.player_score.mean(), "other": rest.mean(),
                          "difference": g.player_score.mean() - rest.mean(), "after_opening": g.after_opening.median(),
                          "clear": not low <= g.player_score.mean() <= high}
        columns = ["games", "score", "other", "difference", "after_opening", "clear"]
        return pd.DataFrame(rows, index=columns).T.infer_objects().sort_values("difference", ascending=False)

    def opening_table(self, good: bool) -> pd.DataFrame:
        t = self.openings
        t = t[t.difference > 0] if good else t[t.difference < 0][::-1]
        t = t.head(self.settings["show"]["openings"])
        move = self.settings["position"]["after_opening_move"]
        out = pd.DataFrame({"games": t.games, "your score": t.score.map(pct), "your other games": t.other.map(pct),
                            f"typical evaluation after move {move}": [signed(v / 100) for v in t.after_opening],
                            "how sure": np.where(t.clear.astype(bool), "clear", "could be chance")}, index=t.index)
        out.index.name = "opening"
        return out

    def clear_openings(self, good: bool) -> list[str]:
        t = self.openings[self.openings.clear.astype(bool)]
        return list(t.index[t.difference > 0] if good else t.index[t.difference < 0][::-1])

    def weakest_opening(self) -> pd.Series | None:
        t = self.opening_table(good=False)
        return None if t.empty else t.iloc[0]

    @cached_property
    def bots(self) -> pd.DataFrame:
        """Your results per bot family and level, for levels with enough games."""
        t = self.by_level.dropna(subset=["bot_level"])
        t = t[t.games >= self.settings["samples"]["games_per_bot_level"]].copy()
        t["bot"] = t.bot_family + " " + t.bot_level.astype(int).astype(str)
        t["score"] = t.score_pct / 100
        return t.set_index("bot")

    def hardest_beaten(self) -> pd.DataFrame:
        """In each bot family, the highest level where you score more than an even match."""
        t = self.bots[self.bots.score > self.settings["even_match"]["highest_score"]]
        t = t.sort_values("bot_level").groupby("bot_family", sort=False).tail(1).sort_values("games", ascending=False)
        out = pd.DataFrame({"games": t.games, "your score": t.score.map(pct), "your accuracy": t.player_accuracy_mean,
                            "the bot's accuracy": t.bot_accuracy_mean}, index=t.index)
        out.index.name = "bot"
        return out

    def even_matches(self) -> pd.DataFrame:
        """Bots you score about half the points against: hard enough to punish errors, close enough to beat."""
        limits = self.settings["even_match"]
        t = self.bots[self.bots.score.between(limits["lowest_score"], limits["highest_score"])].sort_values("games", ascending=False)
        out = pd.DataFrame({"games": t.games, "your score": t.score.map(pct)}, index=t.index)
        out.index.name = "bot"
        return out

    # ---- errors and what they cost ---------------------------------------

    def consequence(self, row) -> str:
        """What a move allowed or gave away, judged by Stockfish's best reply."""
        board, played = board_at(row.epd_before), chess.Move.from_uci(row.uci)
        taken = captured(board, played)
        board.push(played)
        if board.is_stalemate():
            return "Stalemated the opponent"
        if board.is_insufficient_material():
            return "Traded into a dead draw"
        if row.own_mate > 0:
            return "Let a forced mate slip"
        if row.next_own_mate > 0:
            return "Allowed a forced mate"
        lost = 0 if pd.isna(row.next_best_takes) else row.next_best_takes - taken      # an even trade hangs nothing
        for piece, name in ((chess.QUEEN, "queen"), (chess.ROOK, "rook"), (chess.KNIGHT, "minor piece"), (chess.PAWN, "pawn")):
            if lost >= PIECE_VALUE[piece]:
                return f"Hung a {name}"
        return "Missed a capture" if row.best_takes > 0 else "Other (positional or deeper tactic)"

    @cached_property
    def explained(self) -> pd.DataFrame:
        """The misses, mistakes and blunders of both sides with why each one went wrong (see positions.py)."""
        t = self.moves[self.moves.group == "costly"].copy()
        text = lambda v: v if isinstance(v, str) else None
        mate = lambda v: 0 if pd.isna(v) else v
        whys = [why_costly(r.epd_before, r.uci, text(r.best_move), text(r.next_best_move), mate=mate(r.own_mate),
                           reply_mate=mate(r.next_own_mate), missed=r.label == "miss", tactic=self.settings["pieces"]["tactic_value"])
                for r in t.itertuples()]
        t["cause"], t["lost"], t["reply"] = [w.cause for w in whys], [w.lost for w in whys], [w.reply for w in whys]
        # An overlooked threat is new when the opponent could not have carried it out a move earlier.
        t["new_threat"] = [r.cause == "threat" and not (isinstance(r.previous_epd, str) and was_threatened(r.previous_epd, r.reply, r.lost))
                           for r in t.itertuples()]
        return t

    @cached_property
    def costly(self) -> pd.DataFrame:
        """Your misses, mistakes and blunders with what each one allowed, and why."""
        t = self.explained[self.explained.is_player].copy()
        t["consequence"] = [self.consequence(r) for r in t.itertuples()] if len(t) else []
        return t

    @cached_property
    def reasons(self) -> pd.DataFrame:
        """How often each cause was behind a costly move, and what share of the damage it did; the most harmful first."""
        t, ids = self.explained, self.games.match_id
        moves = with_a_choice(self.moves).groupby(["match_id", "is_player"]).size().unstack(fill_value=0).reindex(ids, fill_value=0)
        rows, tallies = {}, []
        for cause, (title, about, *_) in CAUSES.items():
            part = t[t.cause == cause]
            by_game = part.groupby(["match_id", "is_player"]).size().unstack(fill_value=0).reindex(ids, fill_value=0)
            tallies.append([side.reindex(columns=[who], fill_value=0)[who].to_numpy(float) for who in (True, False) for side in (by_game, moves)])
            yours = part[part.is_player]
            rows[cause] = {"title": title, "about": about, "moves": len(yours), "damage": yours.points_lost.sum()}
        out = pd.DataFrame(rows).T.infer_objects()
        _, out["you"], out["opponents"], low, high = self._compare(np.array(tallies))
        out["share"] = out.damage / out.damage.sum() if out.damage.sum() else 0.0
        out["against"] = np.select([out.moves < self.settings["samples"]["skill_chances"], low > 0, high < 0],
                                   ["too few to say", "more often", "less often"], "about the same")
        return out.sort_values("damage", ascending=False)

    def reason_chart(self) -> None:
        t = self.reasons[self.reasons.moves > 0]
        first = None if self.main_reason is None else self.main_reason.name
        bars(100 * t.share.set_axis(t.title), "Why your costly moves went wrong", "share of the winning chances they gave away",
             xlabel="% of the damage", texts=[f"{pct(r.share)} ({count(r.moves, 'move')})" for r in t.itertuples()],
             colors=[BAD if cause == first else CONTEXT for cause in t.index])

    def reason_verdict(self) -> str:
        """Which causes happen to you clearly more often than to your opponents."""
        t = self.reasons
        worse, better = (list(t.title[t.against == how].str.lower()) for how in ("more often", "less often"))
        lines = [f"Clearly more often than your opponents: **{listing(worse) or 'none of them'}**.",
                 f"Clearly less often: {listing(better) or 'none of them'}."]
        return " ".join(lines)

    def reason_table(self) -> pd.DataFrame:
        t = self.reasons[self.reasons.moves > 0]
        out = pd.DataFrame({"what happened": t.about, "your moves": t.moves, "share of the damage": t.share.map(pct),
                            "you, per 100 moves": 100 * t.you, "opponents, per 100 moves": 100 * t.opponents, "you, compared with them": t.against})
        return out.set_index(pd.Index(t.title, name="why"))

    @property
    def main_reason(self) -> pd.Series | None:
        """The cause that did the most damage, other than "other"."""
        t = self.reasons[(self.reasons.moves > 0) & (self.reasons.index != "other")]
        return None if t.empty else t.iloc[0]

    def evidence(self, cause: str) -> str:
        """A sentence or two on your own moves with this cause."""
        t = self.costly[self.costly.cause == cause]
        lost = t[t.reply.notna() & (t.lost < MATE)]
        if t.empty:
            return ""
        parts = []
        if cause == "threat":
            parts.append(f"In **{pct(t.new_threat.mean())}** of them the opponent's last move had just made the threat; in the others it had been "
                         "there for longer")
        if len(lost):
            boards = [board_at(e) for e in lost.epd_before]
            takers = pd.Series([chess.piece_name(moving_piece(b, r)) for b, r in zip(boards, lost.reply)]).value_counts(normalize=True)
            top = [f"a {name} ({pct(share)})" for name, share in takers.head(self.settings["show"]["takers"]).items()]
            parts.append(f"The piece that did the damage was most often {' or '.join(top)}")
        if cause == "threat" and len(t) > len(lost):
            parts.append(f"{count(len(t) - len(lost), 'time')} the threat was checkmate")
        return ". ".join(parts) + "." if parts else ""

    def habit(self) -> str:
        """The one thing to change first, with the evidence and a question to ask."""
        r = self.main_reason
        if r is None:
            return "No costly moves to learn from yet."
        _, _, question, theme = CAUSES[r.name]
        compared = {"more often": ", and it happens to you more often than to your opponents", "less often": ", though to your opponents even more often"}
        return "\n".join([
            f"**{r.title}**: {r.about}.",
            f"* **Evidence:** {count(r.moves, 'move')}, {pct(r.share)} of all the damage your costly moves did, more than any other reason"
            f"{compared.get(r.against, '')}. {self.evidence(r.name)}",
            f"* **Ask before every move:** *{question}*",
            f"* **Practise:** lichess.org/training/{theme}, and {self.puzzle_list('chances' if r.name == 'chance' else 'safety')} in the **Train** tab.",
        ])

    def habit_table(self) -> pd.DataFrame:
        t = self.reasons[(self.reasons.moves > 0) & (self.reasons.index != "other")]
        out = pd.DataFrame({"share of the damage": t.share.map(pct), "a question that catches it": [CAUSES[c][2] for c in t.index],
                            "puzzles on lichess": [f"lichess.org/training/{CAUSES[c][3]}" for c in t.index]})
        return out.set_index(pd.Index(t.title, name="habit"))

    AREAS = {"finishing": ("Did not win despite a forced mate", "Let a forced mate slip", "Stalemated the opponent", "Traded into a dead draw"),
             "safety": ("Hung a pawn", "Hung a minor piece", "Hung a rook", "Hung a queen", "Allowed a forced mate"),
             "chances": ("Missed a capture",)}

    @cached_property
    def lost_points(self) -> pd.DataFrame:
        """One cause for every game you did not win, and the points it cost (loss 1, draw 0.5)."""
        g = self.course[self.course.player_result != "win"]
        worst = self.mine[self.mine.match_id.isin(g.index)].sort_values("points_lost", ascending=False).drop_duplicates("match_id")
        cause = pd.Series({r.match_id: self.consequence(r) for r in worst.itertuples()}, dtype=object).reindex(g.index)
        last = self.mine.sort_values("ply").groupby("match_id").you_after.last().reindex(g.index)
        better = self.settings["position"]["better_cp"]
        cause[(g.end_condition == "resignation") & (last > -better)] = "Resigned a playable position"
        cause[g.index.isin(self.mine[self.mine.own_mate > 0].match_id)] = "Did not win despite a forced mate"
        cause[g.end_condition == "disconnection"] = "Disconnected"
        area = {c: a for a, causes in self.AREAS.items() for c in causes}
        return pd.DataFrame({"cause": cause, "points": 1 - g.player_score, "area": cause.map(area).fillna("other")})

    def causes(self) -> pd.DataFrame:
        return self.lost_points.groupby("cause").points.agg(points="sum", games="size").sort_values("points", ascending=False)

    def area_points(self) -> pd.Series:
        return self.lost_points.groupby("area").points.sum().reindex([*self.AREAS, "other"], fill_value=0.0)

    # ---- finishing -------------------------------------------------------

    @cached_property
    def mates_in_one(self) -> pd.DataFrame:
        t = self.mine[self.mine.own_mate == 1].copy()
        t["given"] = t.san.str.endswith("#")
        t["piece"] = [chess.piece_name(moving_piece(board_at(e), chess.Move.from_uci(b))) for e, b in zip(t.epd_before, t.best_move)]
        return t

    @cached_property
    def forced_mates(self) -> pd.DataFrame:
        """The first forced mate you had in each game, and how many moves longer than needed the win took."""
        t = self.mine[self.mine.own_mate > 0].sort_values("ply").drop_duplicates("match_id").copy()
        t["extra"] = ((t.plies - t.ply) // 2 + 1 - t.own_mate).clip(lower=0)
        return t

    def extra_moves(self) -> pd.Series:
        """Games won by how many moves more than needed they took after the first forced mate."""
        extra = self.forced_mates[self.forced_mates.player_result == "win"].extra
        return self._banded(extra, self.settings["bands"]["extra_moves"]).value_counts(sort=False)

    @cached_property
    def stalemates(self) -> pd.DataFrame:
        """Winning positions you turned into stalemate."""
        ended = (self.mine.ply == self.mine.plies) & (self.mine.final_position == "stalemate")
        return self.mine[ended & (self.mine.own_before >= self.settings["position"]["better_cp"])]

    # ---- phases, time and progress ---------------------------------------

    def by_phase(self) -> pd.DataFrame:
        rate = lambda m: (100 * (m.group == "costly")).groupby(m.phase).mean().reindex(list(PHASES))
        return pd.DataFrame({"you": rate(with_a_choice(self.mine)), "opponents": rate(with_a_choice(self.theirs)),
                             "your moves": self.mine.phase.value_counts().reindex(list(PHASES), fill_value=0)})

    def phase_verdict(self) -> str:
        t = self.by_phase()
        skills = self.skills.loc[[f"Careful play in the {p}" for p in PHASES]]
        behind = [p for p, v in zip(PHASES, skills.verdict) if v == "weakness"]
        ahead = [p for p, v in zip(PHASES, skills.verdict) if v == "strength"]
        against = (f"clearly behind your opponents in the {listing(behind)}" if behind else
                   f"clearly ahead of your opponents in the {listing(ahead)}" if ahead else "level with your opponents in every phase")
        return (f"Most of them come in the **{t.you.idxmax()}**, {num(t.you.max())} per hundred moves. That is partly built in: the same slip costs more "
                f"while the game is still even than when it is already decided. The fair comparison is with your opponents: you are **{against}**.")

    def by_thinking_time(self, level_only: bool = False) -> pd.DataFrame:
        m = self.mine[self.mine.think_s.notna()]
        if level_only:
            m = m[m.own_before.abs() <= self.settings["position"]["level_cp"]]
        band = self._banded(m.think_s, self.settings["bands"]["thinking_seconds"], unit=" s", whole_numbers=False)
        t = (100 * (m.group == "costly")).groupby(band, observed=False).agg(["mean", "size"]).set_axis(["costly", "moves"], axis=1)
        return t[t.moves >= self.settings["samples"]["moves_per_time_band"]]

    def thinking_verdict(self) -> str:
        """Do longer thinks go with fewer errors? Also asked for level positions only, where every move is a real choice."""
        words = []
        for t, where in ((self.by_thinking_time(), ""), (self.by_thinking_time(level_only=True), " in level positions")):
            if len(t) > 1:
                words.append(f"{num(t.costly.iloc[0])} costly moves per 100 at {t.index[0]} and {num(t.costly.iloc[-1])} at {t.index[-1]}{where}")
        if not words:
            return "There are not enough timed moves yet."
        t = self.by_thinking_time()
        advice = ("Long thinks come with more errors, not fewer. That does not make thinking harmful, because hard positions cause both. It does "
                  "mean that extra time alone does not catch your errors; a fixed check before each move might."
                  if t.costly.iloc[-1] > t.costly.iloc[0] else "Taking your time goes with fewer errors.")
        return f"You make {'; '.join(words)}. {advice}"

    @cached_property
    def months(self) -> pd.DataFrame:
        m, limit = self.mine, self.settings["samples"]["moves_per_month"]
        rate = lambda name: (100 * (m.group == name)).groupby(m.month).mean()
        t = pd.DataFrame({"strong": rate("strong"), "costly": rate("costly"), "moves": m.groupby("month").size()})
        t = t.join(self.games.groupby("month").agg(score=("player_score", "mean"), accuracy=("player_accuracy", "mean"), games=("match_id", "size")))
        return t[t.moves >= limit]

    def targets(self) -> pd.DataFrame:
        """All your games, your latest months, and your own best month of late as the goal: early months had easier bots."""
        recent = self.settings["samples"]["months_compared"]
        t = self.months.tail(self.settings["samples"]["months_for_target"])
        if t.empty:
            return pd.DataFrame()
        rows, latest = {}, t.tail(recent)
        share = lambda group: 100 * (self.mine.group == group).mean()
        for column, title, best, overall, weights in (
                ("costly", "costly moves per 100", "idxmin", share("costly"), latest.moves),
                ("strong", "strong moves per 100", "idxmax", share("strong"), latest.moves),
                ("accuracy", "accuracy per game", "idxmax", self.games.player_accuracy.mean(), latest.games)):
            month = getattr(t[column], best)()
            rows[title] = {"all games": overall, f"your latest {len(latest)} months": np.average(latest[column], weights=weights),
                           "target": t[column][month], "from your best month": month}
        out = pd.DataFrame(rows).T.infer_objects()
        out.index.name = "measure"
        return out

    # ---- practice --------------------------------------------------------

    def puzzle_list(self, area: str) -> str:
        """The trainer's themes for an area, with the number of puzzles when the page has been built."""
        return listing(f"*{t}* ({self.puzzles[t]} puzzles)" if self.puzzles.get(t) else f"*{t}*" for t in self.THEMES[area])

    THEMES = {"finishing": ("Mate in 1", "Mate in 2", "Avoid stalemate"), "safety": ("Avoid the blunder",), "chances": ("Missed capture",)}

    def weekly_plan(self, titles: dict[str, str]) -> pd.DataFrame:
        """Minutes per area in proportion to its points, in steps of five and at least five."""
        points = self.area_points().drop("other").sort_values(ascending=False)
        if not points.sum():
            return pd.DataFrame()
        share = points / points.sum() * self.settings["practice"]["minutes_per_week"]
        minutes = (5 * (share / 5).round()).clip(lower=5).astype(int)
        minutes.iloc[0] -= minutes.sum() - self.settings["practice"]["minutes_per_week"]
        out = pd.DataFrame({"minutes a week": minutes, "practise": [self.puzzle_list(a) for a in points.index],
                            "points to win back": points.map("{:g}".format)})
        out.index = pd.Index([titles[a] for a in points.index], name="area")
        return out

    @cached_property
    def steady(self) -> pd.DataFrame:
        """Games against bot families you met often enough to compare earlier with later."""
        g = self.games[self.games.bot_level.notna()].sort_values("sequence").copy()
        g = g[g.groupby("bot_family").match_id.transform("size") >= self.settings["samples"]["games_per_bot_family"]]
        costly = self.labels.index[self.labels.group == "costly"]
        g["costly"] = g[[f"player_{c}" for c in costly]].sum(axis=1)
        g["costly_rate"], g["score"] = 100 * g.costly / g.player_moves, 100 * g.player_score
        return g

    def halves(self) -> pd.DataFrame:
        """Costly moves per 100 in the earlier and the later half of your games against each bot family."""
        rows = {}
        for family, g in self.steady.groupby("bot_family"):
            parts = np.array_split(np.arange(len(g)), 2)
            early, late = (g.iloc[i] for i in parts)
            rate = lambda p: 100 * p.costly.sum() / p.player_moves.sum()
            rows[family] = {"games": len(g), "early": rate(early), "late": rate(late)}
        return pd.DataFrame(rows, index=["games", "early", "late"]).T.sort_values("games")

    @cached_property
    def change(self) -> pd.DataFrame:
        """Change from the earlier to the later half of your games, with and without allowing for the bots you were given."""
        rows = {}
        for title, column, weight in (("costly moves per 100", "costly_rate", "player_moves"), ("score, in points out of 100", "score", None)):
            for adjusted in (True, False):
                rows[title, "against the same bots" if adjusted else "all games"] = self._change(column, weight, adjusted)
        return pd.DataFrame(rows, index=["change", "low", "high"]).T

    def change_table(self) -> pd.DataFrame:
        t = self.change
        cell = lambda r: "n/a" if pd.isna(r.change) else f"{signed(r.change)} ({signed(r.low)} to {signed(r.high)})"
        out = pd.DataFrame({(what, how): {"value": cell(r)} for (what, how), r in t.iterrows()}).T["value"].unstack()
        out.index.name = "later half against earlier half (likely range)"
        return out[["against the same bots", "all games"]]

    def change_verdicts(self) -> list[str]:
        lines = []
        for (what, how), r in self.change.iterrows():
            if how != "against the same bots" or pd.isna(r.change):
                continue
            better = (r.change < 0) == what.startswith("costly")
            verdict = "no clear change, the range includes zero" if r.low <= 0 <= r.high else "a clear improvement" if better else "clearly worse"
            lines.append(f"**{what.split(',')[0].capitalize()}**, against the same bots: {verdict}.")
        return lines or ["Not enough games against the same kind of bot yet."]

    def _change(self, column, weight, adjusted):
        g, rng = self.steady, self._rng()
        if len(g) < self.settings["samples"]["games_per_bot_family"]:
            return [np.nan] * 3

        order = g.groupby("bot_family").sequence if adjusted else g.sequence
        g = g.assign(later=(order.rank(pct=True) > 0.5).astype(float))

        def change(d):
            x = [d.later.to_numpy()]
            if adjusted:                                  # compare only within a family, at equal level
                for family in g.bot_family.unique():
                    member, level = (d.bot_family == family).to_numpy(), d.bot_level.to_numpy(float)
                    x.append(member.astype(float))
                    if len(np.unique(level[member])) >= self.settings["samples"]["levels_to_adjust"]:
                        x.append(np.where(member, (level - level[member].mean()) / level[member].std(), 0.0))
            else:
                x.append(np.ones(len(d)))
            root = np.sqrt(d[weight].to_numpy(float)) if weight else np.ones(len(d))
            return np.linalg.lstsq(np.column_stack(x) * root[:, None], d[column].to_numpy(float) * root, rcond=None)[0][0]

        again = [change(g.iloc[rng.integers(0, len(g), len(g))]) for _ in range(self.settings["statistics"]["resamples"] // 4)]
        return [change(g), *np.percentile(again, self._tails())]

    # ---- rating ----------------------------------------------------------

    @cached_property
    def ratings(self) -> pd.DataFrame:
        """Your games against people, oldest first, with the rating estimated after each (empty while there are too few)."""
        s, confidence = self.settings["rating"], self.settings["statistics"]["confidence"]
        g = self.games[(self.games.opponent_type != "bot") & self.games.opponent_rating.notna()].sort_values("sequence", ignore_index=True)
        rows = []
        for i in range(len(g)):
            until = g.iloc[:i + 1].tail(s["latest_games"])
            recent = until[~(until.timestamp < g.timestamp[i] - pd.Timedelta(days=s["within_days"]))]         # undated games stay
            enough = len(recent) >= s["fewest_games"]
            found = rating.performance(recent.opponent_rating, recent.player_score, confidence) if enough else (np.nan,) * 3
            rows.append((len(recent), *found))
        return g.join(pd.DataFrame(rows, columns=["used", "estimate", "low", "high"], index=g.index))

    def _rounded(self, x: float) -> str:
        step = self.settings["rating"]["round_to"]
        return f"{step * round(x / step):,}"

    def rating_line(self) -> str:
        """The estimate in one sentence."""
        s, t = self.settings["rating"], self.ratings
        if t.empty or pd.isna(t.estimate.iloc[-1]):
            have = 0 if t.empty else t.used.iloc[-1]
            return (f"**Rating:** no estimate yet. It takes {s['fewest_games']} games against people within {s['within_days']} days, "
                    f"and you have {have}.")
        last = t.iloc[-1]
        return (f"**Rating:** about **{self._rounded(last.estimate)}** on Duolingo's scale, and {self._rounded(last.low)} to {self._rounded(last.high)} would "
                f"also fit your latest {count(last.used, 'game')} against people.")

    def rating_table(self) -> pd.DataFrame:
        t = self.ratings
        rows: dict[str, str] = {}
        if len(self.shown):
            rows["Duolingo's own rating"] = whole(self.shown.iloc[-1])
        if len(t) and pd.notna(t.estimate.iloc[-1]):
            last, g = t.iloc[-1], t.tail(t.used.iloc[-1])
            points = g.player_result.value_counts()
            rows |= {"estimate from your results": self._rounded(last.estimate),
                     f"likely range ({pct(self.settings['statistics']['confidence'])})": f"{self._rounded(last.low)} to {self._rounded(last.high)}",
                     "games against people": whole(len(g)), "average rating of the opponents": whole(g.opponent_rating.mean()),
                     "won, drawn, lost": ", ".join(str(points.get(result, 0)) for result in RESULT_WORDS),
                     "your accuracy, and theirs": f"{num(g.player_accuracy.mean())} and {num(g.opponent_accuracy.mean())}"}
        out = pd.DataFrame({"value": rows}, dtype=object)
        out.index.name = "rating"
        return out

    def rating_verdict(self) -> list[str]:
        """What the estimate says about Duolingo's number, and how to make it more exact."""
        s, t, lines = self.settings["rating"], self.ratings, []
        if len(self.shown) > 1:
            first = self.shown.index[0]
            lines.append(f"Duolingo had you at {whole(self.shown.iloc[0])} on {first:%d %b %Y} and at {whole(self.shown.iloc[-1])} on "
                         f"{self.shown.index[-1]:%d %b %Y}. The highest in between was {whole(self.shown.max())}, as far as your downloads show.")
        if t.empty or pd.isna(t.estimate.iloc[-1]):
            return lines
        last = t.iloc[-1]
        if len(self.shown):
            shown = self.shown.iloc[-1]
            lines.append("Duolingo's number **fits** your results against people." if last.low <= shown <= last.high else
                         f"Duolingo's number is **{'higher' if shown > last.high else 'lower'}** than your results against people suggest.")
        missing = rating.games_needed(s["wanted_margin"], self.settings["statistics"]["confidence"]) - last.used
        if missing > 0:
            lines.append(f"About {count(missing, 'more game', 'more games')} against people would narrow the range to {s['wanted_margin']} points either way.")
        return lines

    @cached_property
    def own_rating(self) -> tuple[float, str] | None:
        """Your rating on Duolingo's scale and where it comes from: Duolingo's latest number, or else the estimate."""
        if len(self.shown):
            return self.shown.iloc[-1], "Duolingo's own number"
        estimates = self.ratings.estimate.dropna()
        return (estimates.iloc[-1], "the estimate from your results") if len(estimates) else None

    @cached_property
    def bot_ratings(self) -> pd.DataFrame:
        """The rating that fits your results against each kind of bot, strongest first. Your own rating is the yardstick."""
        rows, fewest, own = {}, self.settings["rating"]["fewest_games_per_bot"], self.own_rating
        bots = self.games[self.games.opponent_type == "bot"]
        for family, g in bots.groupby("bot_family"):
            for some in _neighbouring_levels(g, fewest):
                if own is None or len(some) < fewest:
                    continue
                found = rating.performance([own[0]] * len(some), 1 - some.player_score, self.settings["statistics"]["confidence"])
                rows[_levels_label(family, some.bot_level)] = {**found._asdict(), "games": len(some), "score": some.player_score.mean(),
                                                               "accuracy": some.opponent_accuracy.mean()}
        t = pd.DataFrame.from_dict(rows, orient="index", columns=["rating", "low", "high", "games", "score", "accuracy"])
        return t.sort_values("rating", ascending=False)

    def bot_rating_table(self) -> pd.DataFrame:
        def value(r):           # without a single point for one side, the results only set a limit
            return f"below {self._rounded(r.high)}" if r.score == 1 else f"above {self._rounded(r.low)}" if r.score == 0 else self._rounded(r.rating)

        rows = [{"games": whole(r.games), "your score": pct(r.score), "estimated rating": value(r),
                 "likely range": f"{self._rounded(r.low)} to {self._rounded(r.high)}" if 0 < r.score < 1 else "–",
                 "its accuracy": num(r.accuracy)} for r in self.bot_ratings.itertuples()]
        out = pd.DataFrame(rows, index=self.bot_ratings.index, dtype=object)
        out.index.name = "bot"
        return out

    def bot_rating_notes(self) -> list[str]:
        """What the bots' ratings rest on, and whether their accuracy tells the same story."""
        s, t, own = self.settings["rating"], self.bot_ratings, self.own_rating
        if own is None or t.empty:
            return [f"It takes a rating of your own and {s['fewest_games_per_bot']} games against the same kind of bot."]
        value, source = own
        lines = [f"The yardstick is your rating of {whole(value)} ({source}). If your real strength is different, every bot moves with it."]
        left_out = (self.games.opponent_type == "bot").sum() - t.games.sum()
        if left_out:
            lines.append(f"Left out: {count(left_out, 'game')} against kinds of bots you have met fewer than {s['fewest_games_per_bot']} times.")
        agreement = t.rating.rank().corr(t.accuracy.rank())
        if pd.notna(agreement):
            lines.append(f"The bots' **accuracy** {'puts them in much the same order' if agreement >= s['clear_agreement'] else 'does not put them in this order'} "
                         f"(rank correlation {signed(agreement, 2)}, where one would be the same order). Accuracy also depends on how difficult the positions were.")
        return lines

    # ---- pictures of positions -------------------------------------------

    def gallery(self, rows: pd.DataFrame, caption, one_per_game: bool = True, reply: bool = False) -> None:
        """The newest examples as boards. Blue arrow: Stockfish's choice. Red arrow: what was played instead."""
        rows = rows.sort_values(["timestamp", "ply"], ascending=False)
        rows = (rows.drop_duplicates("match_id") if one_per_game else rows).head(self.settings["show"]["examples"])
        if rows.empty:
            md("*No examples yet.*")
            return
        size = self.settings["show"]["board_px"]
        figures = "".join(
            f'<figure style="margin:0 14px 18px 0;width:{size}px">{diagram(r, size, reply)}'
            f'<figcaption style="font:12px/1.4 sans-serif">{self.when(r)}<br>{caption(r)}</figcaption></figure>'
            for r in rows.itertuples())
        display(HTML(f'<div style="display:flex;flex-wrap:wrap;background:#fff;color:{INK};padding:8px">{figures}</div>'))

    def when(self, row) -> str:
        date = "" if pd.isna(row.timestamp) else f"{row.timestamp:%Y-%m-%d} "
        return f"{date}vs {row.opponent_label}, move {row.move_number}"

    # ---- how it was measured ---------------------------------------------

    def label_rules(self) -> str:
        limits = {r["id"]: r["below"] for r in self.rules["ratings"]}
        special = self.rules["special"]
        title = self.labels.title
        lines, start = [f"* **{title['best']}**: Stockfish's first choice, or a move that loses nothing."], 0.0
        for name, below in limits.items():
            lines.append(f"* **{title[name]}**: loses {start:g} to {below:g} expected points." if below else
                         f"* **{title[name]}**: loses {start:g} or more.")
            start = below
        b, g, m, t = (special[k] for k in ("brilliant", "great", "miss", "tricky"))
        lines += [
            f"* **{title['forced']}**: the only legal move. It is left out when you are compared with your opponents.",
            f"* **{title['book']}**: the position is still on the way to a named opening, and the move is not a mistake.",
            f"* **{title['brilliant']}**: best or excellent, offers a piece for at least {b['min_sacrifice']} pawns more than it takes, by choice, leaves "
            f"{b['min_points_after']:g} expected points or more, and the next best move was not already winning (over {b['max_points_without']:g}).",
            f"* **{title['great']}**: the best move, where every other move loses {g['min_gap']:g} or more. Easy finds do not count: getting "
            "out of check, promoting, taking back, taking something for free, or simply moving an attacked piece away.",
            f"* **{title['miss']}**: gives back what the opponent's mistake had offered (a position worth {m['winning_points']:g} or more) "
            f"without ending up worse than before it, or lets a mate in {m['mate_in']} go (a slower forced mate is no miss).",
            f"* **{title['tricky']}**: good or an inaccuracy, but the opponent has only one good answer, and it is not an easy find either.",
        ]
        return "\n".join(lines)

    def method(self) -> str:
        a, s = self.analysis, self.settings
        limit = f"{a['nodes']:,} positions searched per move" if a.get("nodes") else f"depth {a['depth']}"
        return "\n".join([
            f"* **Engine:** {a['engine']}, {limit} (twice that where two moves are compared). Repetition and the fifty-move rule are not seen. "
            f"Evaluations are capped at ±{a['eval_cap'] / 100:g} pawns.",
            "* **Expected points** run from zero (a certain loss) to one (a certain win) and come from the evaluation with lichess's formula. "
            "Chess.com uses the same limits with its own formula, so a label can differ from Chess.com's.",
            "* **Accuracy** is lichess's measure for a whole game: one hundred when no move made the position worse, and lower with every move that did. An error "
            "costs most while the game is still open, and the sharp parts of a game weigh more. Chess.com's accuracy uses another formula.",
            f"* **You against your opponents:** a skill counts as a strength or a weakness only if the difference keeps its sign in "
            f"{pct(s['statistics']['confidence'])} of samples when the games are drawn again at random. With {len(self.skills)} skills, "
            f"about {num((1 - s['statistics']['confidence']) * len(self.skills))} would pass by chance alone.",
            "* **The opponents** are nearly all Duolingo bots that make mistakes on purpose. Being better than them is not the same as being good, "
            "and which bots you get changes over time.",
            "* **Thresholds** are in `config/insights.json` and `config/move_labels.json`.",
        ])

    # ---- small things ----------------------------------------------------

    def _tails(self) -> tuple[float, float]:
        out = 100 * (1 - self.settings["statistics"]["confidence"]) / 2
        return out, 100 - out

    def _rng(self) -> np.random.Generator:
        return np.random.default_rng(self.settings["statistics"]["seed"])

    @staticmethod
    def _pawns(cp: float) -> str:
        return f"{cp / 100:g}"

    @staticmethod
    def _banded(values: pd.Series, edges, unit: str = "", whole_numbers: bool = True) -> pd.Series:
        """Values in bands: under the first edge, between two edges, the last edge or more."""
        names = [(f"{edges[0] - 1}" if edges[0] == 1 else f"0–{edges[0] - 1}") if whole_numbers else f"under {edges[0]}{unit}"]
        for low, high in zip(edges, edges[1:]):
            top = high - 1 if whole_numbers else high
            names.append(f"{low}{unit}" if low == top else f"{low}–{top}{unit}")
        return pd.cut(values, [-np.inf, *edges, np.inf], right=False, labels=[*names, f"{edges[-1]}{unit} or more"])


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _opponent_label(game) -> str:
    if game.opponent_type != "bot":
        return "a person"
    return game.bot_family if pd.isna(game.bot_level) else f"{game.bot_family} {int(game.bot_level)}"


def _neighbouring_levels(games: pd.DataFrame, fewest: int) -> list[pd.DataFrame]:
    """The games against one bot family by level, with neighbouring levels together until each part has enough games."""
    parts: list[list[pd.DataFrame]] = [[]]
    for _, some in games.groupby("bot_level", dropna=False):
        if sum(map(len, parts[-1])) >= fewest:
            parts.append([])
        parts[-1].append(some)
    if len(parts) > 1 and sum(map(len, parts[-1])) < fewest:
        parts[-2:] = [parts[-2] + parts[-1]]
    return [pd.concat(part) for part in parts]


def _levels_label(family: str, levels: pd.Series) -> str:
    known = levels.dropna().astype(int)
    if known.empty:
        return family
    return f"{family} {known.min()}" if known.min() == known.max() else f"{family} {known.min()}–{known.max()}"


def _opponent_ratings(envelopes: list[dict]) -> dict[str, float | None]:
    """The opponent's rating before each game. The one in `detail` is newer: it belongs to the day of the download."""
    return {str(e["matchId"]): (e.get("summary") or {}).get("opponentEloRating") for e in envelopes}


def _shown_ratings(history: Path) -> pd.Series:
    """Your own rating as Duolingo gave it with every download, by date."""
    paths = sorted(history.glob("*.json"))
    dates = pd.to_datetime([path.stem for path in paths], format="%Y%m%dT%H%M%SZ")
    return pd.Series([_json(path).get("eloRating") for path in paths], index=dates, dtype=float).dropna()


def _thinking_times(envelopes: list[dict]) -> pd.DataFrame:
    """Seconds between the opponent's move and yours, from Duolingo's own timestamps (0 is a placeholder)."""
    rows = []
    for envelope in envelopes:
        times = envelope["detail"]["match"].get("moveTimestamps") or []
        rows += [(str(envelope["matchId"]), i + 2, (b - a) / 1000) for i, (a, b) in enumerate(zip(times, times[1:])) if a and b and b >= a]
    return pd.DataFrame(rows, columns=["match_id", "ply", "think_s"])


def _puzzle_counts(page: Path) -> dict[str, int]:
    """How many puzzles of each theme the practice page has; empty without the page."""
    if not page.is_file():
        return {}
    data = json.loads(page.read_text(encoding="utf-8").split('id="data">', 1)[1].split("</script>", 1)[0])
    themes = pd.Series([p["theme"] for p in data["puzzles"]], dtype=object).value_counts()
    return {title: int(themes.get(theme, 0)) for theme, title in data["themes"].items()}


def load(data_dir: Path | str | None = None) -> Data:
    """Everything the notebooks need. The folder is data/, or DUOCHESS_DATA when that is set."""
    data = Path(data_dir or os.environ.get("DUOCHESS_DATA") or REPO / "data")
    tables = data / "analysis"
    if not (tables / "analysis.json").is_file():
        raise FileNotFoundError(f"No current analysis in {tables}: run `python exporter/cli.py update` first.")
    rules, settings = _json(REPO / "config" / "move_labels.json"), _json(REPO / "config" / "insights.json")
    labels = pd.DataFrame(rules["labels"]).set_index("id")

    games = pd.read_csv(tables / "games.csv", parse_dates=["timestamp"])
    games["timestamp"] = pd.to_datetime(games.timestamp)
    games["month"] = games.timestamp.dt.strftime("%Y-%m")
    games["opponent_label"] = [_opponent_label(g) for g in games.itertuples()]
    envelopes = [_json(path) for path in sorted((data / "raw").glob("*.json"))]
    games["opponent_rating"] = games.match_id.map(_opponent_ratings(envelopes)).astype(float)

    moves = pd.read_csv(tables / "moves.csv")
    about_game = ["match_id", "player_color", "player_result", "end_condition", "final_position", "plies", "month", "timestamp",
                  "opponent_label", "sequence"]
    moves = moves.merge(games[about_game], on="match_id", validate="many_to_one").sort_values(["sequence", "ply"], ignore_index=True)
    moves["group"] = moves.label.map(labels.group)
    moves["best_takes"] = [best_move_wins(e, b) for e, b in zip(moves.epd_before, moves.best_move)]

    # The table's evaluations are White's. own_ is the side that moves, you_ is always your side: + is good.
    mover = np.where(moves.mover == "white", 1, -1)
    you = np.where(moves.player_color == "white", 1, -1)
    moves["own_before"], moves["own_after"] = moves.eval_before_cp * mover, moves.eval_after_cp * mover
    moves["you_before"], moves["you_after"] = moves.eval_before_cp * you, moves.eval_after_cp * you
    moves["own_mate"] = moves.mate_before * mover          # > 0: can force mate in that many; < 0: is being mated
    by_game = moves.groupby("match_id")
    moves = moves.join(by_game[["best_move", "own_mate", "best_takes"]].shift(-1).add_prefix("next_"))
    moves["previous_epd"] = by_game.epd_before.shift(1)
    moves["previous_rating"], moves["own_previous_group"] = by_game.rating.shift(1), by_game.group.shift(2)
    moves = moves.merge(_thinking_times(envelopes), on=["match_id", "ply"], how="left")

    return Data(games=games, moves=moves, by_level=pd.read_csv(tables / "results_by_bot_level.csv"), labels=labels,
                rules=rules, settings=settings, analysis=_json(tables / "analysis.json"), puzzles=_puzzle_counts(data / "chess.html"),
                shown=_shown_ratings(data / "history"))


# --------------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------------


def _title(ax, title: str, subtitle: str = "") -> None:
    ax.set_title(title, loc="left", color=INK, fontsize=12, pad=26 if subtitle else 10)
    if subtitle:
        ax.text(0, 1.03, subtitle, transform=ax.transAxes, color=INK_2, fontsize=9, va="bottom")


def _show() -> None:
    plt.tight_layout()
    plt.show()


def bars(values: pd.Series, title: str, subtitle: str = "", xlabel: str = "", texts=None, colors=YOU) -> None:
    """Horizontal bars, first row on top, each with its value."""
    if values.empty:
        md("*Nothing to show yet.*")
        return
    fig, ax = plt.subplots(figsize=(9, 0.42 * len(values) + 1.4))
    texts = [num(v, 0) for v in values] if texts is None else list(texts)
    drawn = ax.barh(range(len(values)), values, color=colors, height=0.62)
    ax.bar_label(drawn, texts, padding=4, color=INK, fontsize=9)
    ax.set_yticks(range(len(values)), values.index)
    ax.invert_yaxis()
    ax.set_xlim(0, max(values.max(), 1e-9) * 1.25)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel(xlabel)
    _title(ax, title, subtitle)
    _show()


def columns(values: pd.Series, title: str, subtitle: str = "", ylabel: str = "", notes=None) -> None:
    """Vertical bars in the order given (time, sizes), each with its value; `notes` go under the names."""
    if values.empty:
        md("*Nothing to show yet.*")
        return
    fig, ax = plt.subplots()
    drawn = ax.bar(range(len(values)), values, color=YOU, width=0.6)
    digits = 0 if pd.api.types.is_integer_dtype(values) else 1
    ax.bar_label(drawn, [num(v, digits) for v in values], padding=3, color=INK, fontsize=9)
    ax.set_xticks(range(len(values)), [f"{i}\n{n}" for i, n in zip(values.index, notes)] if notes is not None else values.index)
    ax.set_ylim(0, max(values.max(), 1e-9) * 1.18)
    ax.grid(axis="x", visible=False)
    ax.set_ylabel(ylabel)
    _title(ax, title, subtitle)
    _show()


def quality(d: Data, title: str) -> None:
    """All moves with a choice in four groups, for you and for your opponents."""
    fig, ax = plt.subplots(figsize=(9, 2.3))
    for y, side in enumerate((d.mine, d.theirs)):
        left, share = 0.0, with_a_choice(side).group.value_counts(normalize=True)
        for group, (name, color, ink) in GROUPS.items():
            width = 100 * share.get(group, 0.0)
            ax.barh(y, width, left=left, color=color, edgecolor="white", linewidth=1.5, height=0.62, label=name if y == 0 else None)
            if width >= 4:
                ax.text(left + width / 2, y, f"{width:.0f}%", ha="center", va="center", color=ink, fontsize=9)
            left += width
    names = d.labels.drop(index="forced").groupby("group", sort=False).title.agg(", ".join).str.lower()
    ax.set_yticks([0, 1], ["You", "Opponents"])
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.xaxis.set_visible(False)
    ax.grid(visible=False)
    ax.spines[["left", "bottom"]].set_visible(False)
    ax.legend(loc="upper left", bbox_to_anchor=(0, -0.02), ncols=len(GROUPS), borderaxespad=0)
    _title(ax, title)
    _show()
    md("; ".join(f"*{name}*: {names[group]}" for group, (name, *_) in GROUPS.items() if group in names) + ". Forced moves are left out.")


def skill_chart(d: Data, verdict: str, title: str) -> None:
    """You against your opponents for every skill with the given verdict."""
    t = d.skills[d.skills.verdict == verdict]
    t = t if verdict == "strength" else t[::-1]
    if t.empty:
        return
    fig, ax = plt.subplots(figsize=(9, 0.5 * len(t) + 1.5))
    y = np.arange(len(t))
    ax.hlines(y, 100 * t.opponents, 100 * t.you, color=GRID, linewidth=3, zorder=1)
    for column, color, name in (("opponents", CONTEXT, "Opponents"), ("you", YOU, "You")):
        ax.scatter(100 * t[column], y, s=70, color=color, edgecolor="white", linewidth=1.5, zorder=2, label=name)
    for row, skill in enumerate(t.itertuples()):
        right = skill.you > skill.opponents
        ax.annotate(pct(skill.you), (100 * skill.you, row), xytext=(8 if right else -8, 0), textcoords="offset points",
                    ha="left" if right else "right", va="center", color=INK, fontsize=9)
    ax.set_yticks(y, t.index)
    ax.set_ylim(len(t) - 0.4, -0.6)
    ax.set_xlim(0, 108)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("% of chances (further right is better)")
    ax.legend(loc="lower right", bbox_to_anchor=(1, 1), ncols=2, borderaxespad=0.2)
    _title(ax, title)
    _show()


def paired_columns(t: pd.DataFrame, title: str, ylabel: str) -> None:
    """You next to your opponents for each row of a table with the columns "you" and "opponents"."""
    fig, ax = plt.subplots()
    x = np.arange(len(t))
    for shift, column, color, name in ((-0.2, "you", YOU, "You"), (0.2, "opponents", CONTEXT, "Opponents")):
        drawn = ax.bar(x + shift, t[column], 0.38, color=color, edgecolor="white", linewidth=1.5, label=name)
        ax.bar_label(drawn, [num(v) for v in t[column]], padding=2, color=INK if column == "you" else INK_2, fontsize=9)
    ax.set_xticks(x, [f"{str(i).capitalize()}\n{n:,} of your moves" for i, n in zip(t.index, t["your moves"])])
    ax.set_ylim(0, np.nanmax([t.you.max(), t.opponents.max(), 1e-9]) * 1.25)
    ax.grid(axis="x", visible=False)
    ax.set_ylabel(ylabel)
    ax.legend(loc="lower right", bbox_to_anchor=(1, 1), ncols=2, borderaxespad=0.2)
    _title(ax, title)
    _show()


def month_lines(months: pd.DataFrame, title: str, subtitle: str = "") -> None:
    """Strong and costly moves per 100 and accuracy, by month."""
    if months.empty:
        md("*No month has enough moves yet.*")
        return
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.4))
    for ax, column, color, name in zip(axes, ("accuracy", "strong", "costly"), (YOU, YOU, BAD),
                                       ("Accuracy per game", "Strong moves per 100", "Costly moves per 100")):
        ax.plot(range(len(months)), months[column], color=color, linewidth=2, marker="o", markersize=5)
        for i in {0, len(months) - 1}:
            ax.annotate(num(months[column].iloc[i]), (i, months[column].iloc[i]), xytext=(0, 8), textcoords="offset points",
                        ha="center", color=INK, fontsize=9)
        ax.set_xticks(range(len(months)), months.index, rotation=45, ha="right")
        ax.set_ylim(0, months[column].max() * 1.25)
        ax.grid(axis="x", visible=False)
        ax.set_title(name, loc="left", fontsize=10, color=INK_2)
    fig.suptitle(title + (f"\n{subtitle}" if subtitle else ""), x=0.01, ha="left", fontsize=12, color=INK)
    _show()


def rating_chart(d: Data, title: str, subtitle: str = "") -> None:
    """The people you played, by rating and result, and the estimate after each game with its range."""
    t = d.ratings
    if t.empty:
        md("*No games against people yet.*")
        return
    fig, ax = plt.subplots(figsize=(9, 3.8))
    x = np.arange(1, len(t) + 1)
    ax.fill_between(x, t.low, t.high, color=CONTEXT, alpha=0.35, linewidth=0, label="Likely range")
    ax.plot(x, t.estimate, color=INK, linewidth=2, label="Estimate")
    for result, word in RESULT_WORDS.items():
        some = (t.player_result == result).to_numpy()
        if some.any():
            ax.scatter(x[some], t.opponent_rating[some], s=80, color=RESULT_COLORS[result], edgecolor="white", linewidth=1, zorder=3,
                       marker={"win": "o", "draw": "D", "loss": "X"}[result], label=f"You {word}")
    ax.set_xlim(0.5, len(t) + 0.5)
    ax.xaxis.set_major_locator(plt.MaxNLocator(integer=True))
    ax.grid(axis="x", visible=False)
    ax.set_xlabel("your games against people, oldest first")
    ax.set_ylabel("rating (Duolingo)")
    ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1), borderaxespad=0)
    _title(ax, title, subtitle)
    _show()


def then_and_now(halves: pd.DataFrame, title: str, subtitle: str = "") -> None:
    """Earlier against later half, one row per bot family."""
    if halves.empty:
        md("*Not enough games against the same kind of bot yet.*")
        return
    fig, ax = plt.subplots(figsize=(9, 0.5 * len(halves) + 1.6))
    y = np.arange(len(halves))
    ax.hlines(y, halves.early, halves.late, color=GRID, linewidth=3, zorder=1)
    for column, color, name in (("early", CONTEXT, "Earlier half"), ("late", YOU, "Later half")):
        ax.scatter(halves[column], y, s=70, color=color, edgecolor="white", linewidth=1.5, zorder=2, label=name)
    ax.set_yticks(y, [f"{family} ({whole(n)} games)" for family, n in halves.games.items()])
    ax.set_ylim(-0.6, len(halves) - 0.4)
    ax.set_xlim(0, halves[["early", "late"]].max().max() * 1.1)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("your costly moves per 100")
    ax.legend(loc="lower right", bbox_to_anchor=(1, 1), ncols=2, borderaxespad=0.2)
    _title(ax, title, subtitle)
    _show()
