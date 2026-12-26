# Deterministic stand-in for a UCI engine, used by the tests.
# Score = f(text of the FEN it was sent); it also emits lines the driver must
# ignore (info string, a lowerbound score, a second MultiPV line).

include(joinpath(@__DIR__, "fake_engine_score.jl"))

function main()
    fen = ""
    while !eof(stdin)
        line = strip(readline(stdin))
        if line == "uci"
            println("id name FakeFish 1.0")
            println("id author duochess tests")
            println("option name Hash type spin default 16 min 1 max 1024")
            println("uciok")
        elseif line == "isready"
            println("readyok")
        elseif startswith(line, "position fen ")
            fen = line[length("position fen ")+1:end]
        elseif startswith(line, "go")
            cp = fake_cp(fen)
            mate = occursin("MATEIN2", fen)     # never sent by the pipeline; lets tests ask for a mate score
            best, second... = mate ? ["e2e4", "d2d4"] : fake_moves(fen)
            println("info string FakeFish thinking")
            println("info depth 1 seldepth 1 multipv 1 score cp $(cp + 50) lowerbound nodes 10 pv $best")
            println("info depth 2 multipv 1 score $(mate ? "mate -2" : "cp $cp") nodes 20 pv $best")
            isempty(second) || println("info depth 2 multipv 2 score cp $(cp - FAKE_GAP) nodes 20 pv $(only(second))")
            println("bestmove $best ponder e7e5")
        elseif line == "quit"
            break
        end
        flush(stdout)
    end
end

main()
