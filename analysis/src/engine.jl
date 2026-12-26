# Minimal UCI driver for Stockfish (or any UCI engine).
#
# Reproducibility: every position is searched with Threads=1, a fixed node
# (or depth) limit, and a cleared hash (`ucinewgame` + `isready`), from
# `position fen <EPD> 0 1`. The result then depends only on the engine build,
# the limit and the position, never on evaluation order or on which engine
# process ran it, which is what makes the on-disk cache and parallel engines
# safe. Cost: repetition history and the 50-move counter are not sent.

"Engine score from the side to move's point of view."
struct Score
    kind::Symbol   # :cp or :mate
    value::Int     # centipawns, or moves to mate (negative: side to move is mated)
end

"The two best moves of a position, each with its score for the side to move."
struct TwoMoves
    best::String
    score::Score
    second::String
    second_score::Score
end

mutable struct Engine
    proc::Base.Process
    id::String
end

struct SearchLimit
    nodes::Union{Int,Nothing}
    depth::Union{Int,Nothing}
    function SearchLimit(; nodes=nothing, depth=nothing)
        (nodes === nothing) == (depth === nothing) && error("give exactly one of nodes or depth")
        something(nodes, depth) > 0 || error("search limit must be positive")
        new(nodes, depth)
    end
end
go_command(l::SearchLimit) = l.nodes !== nothing ? "go nodes $(l.nodes)" : "go depth $(l.depth)"
limit_tag(l::SearchLimit) = l.nodes !== nothing ? "nodes$(l.nodes)" : "depth$(l.depth)"

function send(e::Engine, cmd::AbstractString)
    write(e.proc, cmd, "\n")
    flush(e.proc)
end

function readline_engine(e::Engine)
    line = readline(e.proc)
    if isempty(line) && eof(e.proc)
        error("UCI engine exited unexpectedly")
    end
    return rstrip(line, ('\r', '\n'))
end

function wait_for(e::Engine, token::AbstractString)
    while true
        line = readline_engine(e)
        line == token && return
    end
end

isready!(e::Engine) = (send(e, "isready"); wait_for(e, "readyok"))

"""
    start_engine(cmd; hash_mb=16) -> Engine

`cmd` is a path or a `Cmd`. Sends the UCI handshake and fixes Threads=1.
"""
function start_engine(cmd; hash_mb::Integer=16)
    proc = open(cmd isa Cmd ? cmd : `$cmd`, "r+")
    e = Engine(proc, "")
    send(e, "uci")
    while true
        line = readline_engine(e)
        startswith(line, "id name ") && (e.id = strip(line[9:end]))
        line == "uciok" && break
    end
    isempty(e.id) && (e.id = "unknown-engine")
    send(e, "setoption name Threads value 1")
    send(e, "setoption name Hash value $hash_mb")
    isready!(e)
    return e
end

function stop_engine(e::Engine)
    try
        send(e, "quit")
    catch
    end
    for _ in 1:50
        process_exited(e.proc) && return
        sleep(0.05)
    end
    kill(e.proc)
end

"""
    parse_info_score(line) -> Score or nothing

Score of an `info` line; ignores `info string`, bound-only scores and
secondary MultiPV lines.
"""
function parse_info_score(line::AbstractString)
    toks = split(line)
    (length(toks) >= 2 && toks[1] == "info" && toks[2] != "string") || return nothing
    j = findfirst(==("multipv"), toks)
    (j !== nothing && j < length(toks) && toks[j+1] != "1") && return nothing
    i = findfirst(==("score"), toks)
    (i === nothing || i + 2 > length(toks)) && return nothing
    kind = toks[i+1]
    kind in ("cp", "mate") || return nothing
    value = tryparse(Int, toks[i+2])
    value === nothing && return nothing
    (i + 3 <= length(toks) && toks[i+3] in ("lowerbound", "upperbound")) && return nothing
    return Score(Symbol(kind), value)
end

"""
    parse_info_line(line) -> (depth, rank, move, Score) or nothing

One line of a search for several moves. Bounds are skipped, as in `parse_info_score`.
"""
function parse_info_line(line::AbstractString)
    toks = split(line)
    (length(toks) >= 2 && toks[1] == "info" && toks[2] != "string") || return nothing
    after(key, n=1) = (j = findfirst(==(key), toks); j === nothing || j + n > length(toks) ? nothing : toks[j+n])
    kind, value, bound = after("score"), after("score", 2), after("score", 3)
    depth, move = after("depth"), after("pv")
    (any(isnothing, (kind, value, depth, move)) || bound in ("lowerbound", "upperbound")) && return nothing
    rank = something(after("multipv"), "1")
    return (parse(Int, depth), parse(Int, rank), String(move), Score(Symbol(kind), parse(Int, value)))
end

"Makes `analyse_two` possible (n = 2) or goes back to one move (n = 1)."
function set_moves!(e::Engine, n::Integer)
    send(e, "setoption name MultiPV value $n")
    isready!(e)
end

"""
    analyse_two(engine, epd, limit) -> TwoMoves

Fresh search for the two best moves. Needs `set_moves!(engine, 2)` and a
position with at least two legal moves. The answer is the deepest search that
was finished: when the budget runs out halfway, the engine can still change its
mind on the strength of a mere bound.
"""
function analyse_two(e::Engine, epd::AbstractString, limit::SearchLimit)
    send(e, "ucinewgame")
    isready!(e)
    send(e, "position fen $epd 0 1")
    send(e, go_command(limit))
    found = Dict{Tuple{Int,Int},Tuple{String,Score}}()      # (depth, rank) -> the last exact line
    while true
        line = readline_engine(e)
        startswith(line, "bestmove") && return two_moves(found, epd)
        info = parse_info_line(line)
        info === nothing || (found[info[1:2]] = info[3:4])
    end
end

function two_moves(found, epd)
    finished(d) = haskey(found, (d, 1)) && haskey(found, (d, 2)) && found[(d, 1)][1] != found[(d, 2)][1]
    depths = sort!([d for (d, rank) in keys(found) if rank == 1])
    top = findlast(finished, depths)
    top === nothing && error("engine gave no two moves for $epd")
    (best, score), (second, second_score) = found[(depths[top], 1)], found[(depths[top], 2)]
    return TwoMoves(best, score, second, second_score)
end

"""
    analyse(engine, epd, limit) -> (Score, bestmove)

Fresh search (hash cleared) of the position given as a 4-field EPD.
"""
function analyse(e::Engine, epd::AbstractString, limit::SearchLimit)
    send(e, "ucinewgame")
    isready!(e)
    send(e, "position fen $epd 0 1")
    send(e, go_command(limit))
    score = nothing
    while true
        line = readline_engine(e)
        if startswith(line, "info")
            s = parse_info_score(line)
            s === nothing || (score = s)
        elseif startswith(line, "bestmove")
            toks = split(line)
            score === nothing && error("engine gave no score for $epd")
            return score, String(length(toks) >= 2 ? toks[2] : "(none)")
        end
    end
end
