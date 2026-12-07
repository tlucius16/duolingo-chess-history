# Append-only on-disk cache of engine evaluations, one TSV per
# (engine build, search limit, hash size). A different Stockfish version or
# limit gets a different file, so cached numbers are never mixed.
#
#   # duochess eval cache v1 | engine=Stockfish 17.1 | limit=nodes100000 | hash=16
#   <epd>\t<cp|mate>\t<value, side to move POV>\t<bestmove>

const CACHE_FORMAT = "duochess eval cache v1"

struct CachedEval
    score::Score
    bestmove::String
end

mutable struct EvalCache
    path::String
    header::String
    data::Dict{String,CachedEval}
    io::Union{IO,Nothing}
    lock::ReentrantLock
    skipped_lines::Int
end

_slug(s) = replace(s, r"[^A-Za-z0-9.]+" => "_")

function cache_path(dir::AbstractString, engine_id::AbstractString, limit::SearchLimit, hash_mb::Integer)
    joinpath(dir, "evals_$(_slug(engine_id))_$(limit_tag(limit))_hash$(hash_mb).tsv")
end

function open_cache(dir::AbstractString, engine_id::AbstractString, limit::SearchLimit, hash_mb::Integer)
    mkpath(dir)
    path = cache_path(dir, engine_id, limit, hash_mb)
    header = "# $CACHE_FORMAT | engine=$engine_id | limit=$(limit_tag(limit)) | hash=$hash_mb"
    data = Dict{String,CachedEval}()
    skipped = 0
    if isfile(path)
        lines = readlines(path)
        (isempty(lines) || lines[1] == header) ||
            error("$path: header $(repr(lines[1])) does not match $(repr(header))")
        for line in Iterators.drop(lines, 1)
            parts = split(line, '\t')
            ok = length(parts) == 4 && parts[2] in ("cp", "mate") && tryparse(Int, parts[3]) !== nothing
            if ok
                data[String(parts[1])] = CachedEval(Score(Symbol(parts[2]), parse(Int, parts[3])), String(parts[4]))
            else
                skipped += 1     # e.g. a line cut short by a crash; it is simply recomputed
            end
        end
    end
    ends_mid_line = isfile(path) && filesize(path) > 0 &&
                    open(f -> (seekend(f); skip(f, -1); read(f, UInt8) != UInt8('\n')), path)
    io = open(path, "a")
    filesize(path) == 0 && println(io, header)
    ends_mid_line && println(io)      # never glue new rows onto a truncated one
    flush(io)
    return EvalCache(path, header, data, io, ReentrantLock(), skipped)
end

Base.haskey(c::EvalCache, epd::AbstractString) = haskey(c.data, epd)
Base.getindex(c::EvalCache, epd::AbstractString) = c.data[epd]
Base.length(c::EvalCache) = length(c.data)

function store!(c::EvalCache, epd::AbstractString, score::Score, bestmove::AbstractString)
    lock(c.lock) do
        c.data[String(epd)] = CachedEval(score, String(bestmove))
        println(c.io, epd, '\t', score.kind, '\t', score.value, '\t', bestmove)
        flush(c.io)
    end
end

function Base.close(c::EvalCache)
    c.io === nothing || close(c.io)
    c.io = nothing
end
