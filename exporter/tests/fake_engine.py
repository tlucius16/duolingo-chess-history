"""A tiny UCI engine for the puzzle tests: always prefers e4d5, by the margin given as argv[1]."""

import sys

margin = int(sys.argv[1])
for line in sys.stdin:
    command = line.strip()
    if command == "uci":
        print("id name FakeFish 1.0")
        print("option name Threads type spin default 1 min 1 max 8")
        print("option name Hash type spin default 16 min 1 max 64")
        print("option name MultiPV type spin default 1 min 1 max 8")
        print("uciok")
    elif command == "isready":
        print("readyok")
    elif command.startswith("go"):
        print("info depth 1 multipv 1 score cp 400 nodes 1 pv e4d5")
        print(f"info depth 1 multipv 2 score cp {400 - margin} nodes 1 pv e1e2")
        print("bestmove e4d5")
    elif command == "quit":
        break
    sys.stdout.flush()
