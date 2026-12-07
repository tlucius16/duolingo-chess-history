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
