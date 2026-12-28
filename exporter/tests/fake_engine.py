"""A tiny UCI engine for the puzzle tests: fake_engine.py MARGIN [BEST SECOND] [cut].

It answers every position with those two moves, MARGIN centipawns apart. A move
can carry the opponent's answer: "e2e4,e7e5". With "cut" it ends like Stockfish
does when its time is up in the middle of a search: with a bound and a single move.
Like a real engine it only plays legal moves: where a move is not legal, it leaves out the
rest of that line, or takes another move.
"""

import sys

import chess

margin = int(sys.argv[1])
answers = [move.split(",") for move in sys.argv[2:4] or ("e4d5", "e1e2")]
board = chess.Board()


def legal_part(moves):
    after, played = board.copy(), []
    for uci in moves:
        if chess.Move.from_uci(uci) not in after.legal_moves:
            break
        after.push_uci(uci)
        played.append(uci)
    return " ".join(played or [next(iter(board.legal_moves)).uci()])


for line in sys.stdin:
    command = line.strip()
    if command == "uci":
        print("id name FakeFish 1.0")
        print("option name Threads type spin default 1 min 1 max 8")
        print("option name Hash type spin default 16 min 1 max 64")
        print("option name MultiPV type spin default 1 min 1 max 500")
        print("uciok")
    elif command == "isready":
        print("readyok")
    elif command.startswith("position fen"):
        fen, _, moves = command.removeprefix("position fen ").partition(" moves ")
        board = chess.Board(fen)
        for uci in moves.split():
            board.push_uci(uci)
    elif command.startswith("go"):
        best, second = map(legal_part, answers)
        print(f"info depth 1 multipv 1 score cp 400 nodes 1 pv {best}")
        print(f"info depth 1 multipv 2 score cp {400 - margin} nodes 1 pv {second}")
        if sys.argv[-1] == "cut":
            print(f"info depth 2 multipv 1 score cp 900 lowerbound nodes 2 pv {best.split()[0]}")
        print(f"bestmove {best.split()[0]}")
    elif command == "quit":
        break
    sys.stdout.flush()
