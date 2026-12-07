"""Regenerate testdata/ (synthetic fixtures shared by the Python and Julia tests).

    python exporter/tools/make_testdata.py

Every game here is either a well-known public-domain game or a hand-built
line; none of it is real Duolingo data. The SAN column comes from
python-chess, so the Julia parser is checked against an independent
implementation.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import chess

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "exporter"))

from duochess.store import atomic_write_json  # noqa: E402

GAMES = {
    # Morphy vs. Duke of Brunswick & Count Isouard, Paris 1858 ("Opera Game"): O-O-O, mate.
    "opera": "e4 e5 Nf3 d6 d4 Bg4 dxe5 Bxf3 Qxf3 dxe5 Bc4 Nf6 Qb3 Qe7 Nc3 c6 Bg5 b5 Nxb5 cxb5 "
    "Bxb5+ Nbd7 O-O-O Rd8 Rxd7 Rxd7 Rd1 Qe6 Bxd7+ Nxd7 Qb8+ Nxb8 Rd8#",
    # Fool's mate: Black mates on move 2.
    "fools_mate": "f3 e5 g4 Qh4#",
    # Shortest known stalemate (Sam Loyd).
    "loyd_stalemate": "e3 a5 Qh5 Ra6 Qxa5 h5 h4 Rah6 Qxc7 f6 Qxd7+ Kf7 Qxb7 Qd3 Qxb8 Qh7 Qxc8 Kg6 Qe6",
    # En passant (exd6), both sides castle kingside, game not finished on the board.
    "en_passant_castle": "e4 Nf6 e5 d5 exd6 exd6 Nf3 Be7 Bc4 O-O O-O Nc6",
    # Capture-promotion to a queen (bxa8=Q) and a capture under-promotion to a knight (hxg8=N).
    "promotions": "a4 b5 axb5 a6 bxa6 Bb7 axb7 Nc6 bxa8=Q Qb8 Qxb8+ Nxb8 h4 g5 hxg5 h6 gxh6 Kd8 "
    "h7 Kc8 hxg8=N",
}

# Synthetic raw envelopes: (matchId, game, playerColor, outcome, opponentName, startTime ms)
ENVELOPES = [
    ("synthetic-opera", "opera", "white", "white", "Bot Oscar", 1735725600000),
    ("synthetic-fools", "fools_mate", "white", "black", "Rival Player", 1738404000000),
    ("synthetic-stalemate", "loyd_stalemate", "black", "draw", None, 1740823200000),
    ("synthetic-castle", "en_passant_castle", "black", "white", "Rival Player", 1743501600000),
    ("synthetic-promo", "promotions", "white", "white", "Bot Oscar", 1746093600000),
]


def build_game(san_text: str) -> dict:
    board = chess.Board()
    uci, san, fens = [], [], [board.fen()]
    for token in san_text.split():
        move = board.parse_san(token)
        san.append(board.san(move))
        uci.append(move.uci())
        board.push(move)
        fens.append(board.fen())
    outcome = board.outcome()
    return {
        "uci": uci,
        "san": san,
        "fens": fens,
        "final_fen": board.fen(),
        "checkmate": board.is_checkmate(),
        "stalemate": board.is_stalemate(),
        "result_on_board": outcome.result() if outcome else None,
    }


def main() -> None:
    games = {name: build_game(text) for name, text in GAMES.items()}
    atomic_write_json(REPO / "testdata" / "synthetic_games.json", games)

    raw_dir = REPO / "testdata" / "raw"
    for old in raw_dir.glob("*.json"):
        old.unlink()
    for match_id, game, color, outcome, opponent, start_ms in ENVELOPES:
        summary = {"matchId": match_id}
        if opponent is not None:
            summary["opponentName"] = opponent
        atomic_write_json(
            raw_dir / f"{match_id}.json",
            {
                "envelope_version": 1,
                "matchId": match_id,
                "fetchedAt": "2026-12-06T00:00:00Z",
                "summary": summary,
                "detail": {
                    "match": {
                        "id": match_id,
                        "playerColor": color,
                        "moveHistory": games[game]["uci"],
                        "outcome": outcome,
                        "status": "finished",
                        "boardFen": games[game]["final_fen"],
                        "startTime": start_ms,
                    }
                },
            },
        )
    print(f"wrote {len(games)} games and {len(ENVELOPES)} envelopes under {REPO / 'testdata'}")


if __name__ == "__main__":
    main()
