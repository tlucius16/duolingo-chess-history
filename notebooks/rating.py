"""An Elo rating estimated from results against rated opponents. Used by chess_insights.py.

Duolingo's own number is a plain Elo rating that moves by a fixed step after every game, so it follows
the last few results and also counts the games against Oscar. The estimate here asks another question:
which rating makes all of these results most likely, and which ratings still fit them?
"""

from __future__ import annotations

from math import ceil, log
from statistics import NormalDist
from typing import NamedTuple

import numpy as np

SCALE = 400         # Elo's definition: this many points ahead means ten points scored for every one lost
REACH = 3000        # how far from the opponents' ratings to look: enough for a hundred wins in a row


class Estimate(NamedTuple):
    rating: float
    low: float
    high: float


def expected(rating, opponent):
    """The share of the points a player scores on average."""
    return 1 / (1 + 10 ** ((opponent - rating) / SCALE))


def performance(opponents, scores, confidence: float) -> Estimate:
    """The most likely rating, and the range of ratings that fit the results (likelihood ratio).

    One draw against the average opponent is added: without it, a player who has won every game would
    have no highest rating at all.
    """
    opponents, scores = np.asarray(opponents, float), np.asarray(scores, float)
    opponents, scores = np.append(opponents, opponents.mean()), np.append(scores, 0.5)
    ratings = np.arange(np.floor(opponents.min()) - REACH, opponents.max() + REACH + 1)
    p = expected(ratings, opponents[:, None])
    fit = (scores[:, None] * np.log(p) + (1 - scores[:, None]) * np.log(1 - p)).sum(axis=0)
    likely = ratings[fit >= fit.max() - _sigmas(confidence) ** 2 / 2]
    return Estimate(float(ratings[fit.argmax()]), float(likely.min()), float(likely.max()))


def games_needed(margin: float, confidence: float) -> int:
    """How many games against equal opponents it takes until the range is `margin` to either side."""
    return ceil((2 * _sigmas(confidence) * SCALE / log(10) / margin) ** 2)


def _sigmas(confidence: float) -> float:
    return NormalDist().inv_cdf((1 + confidence) / 2)
