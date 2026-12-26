# Append-only on-disk caches of engine results, one TSV per (kind of search,
# engine build, search limit, hash size). A different Stockfish version or
# limit gets a different file, so cached numbers are never mixed.
#
#   # duochess eval cache v1 | engine=Stockfish 17.1 | limit=nodes100000 | hash=16
#   <epd>\t<cp|mate>\t<value, side to move POV>\t<bestmove>
#
#   # duochess two-move cache v1 | engine=Stockfish 17.1 | limit=nodes200000 | hash=16
#   <epd>\t<cp|mate>\t<value>\t<best>\t<cp|mate>\t<value>\t<second>

struct CachedEval
    score::Score
    bestmove::String
end

# What each kind of result is called on disk, and how it is written and read back.
cache_format(::Type{CachedEval}) = (prefix = "evals", header = "duochess eval cache v1")
cache_format(::Type{TwoMoves}) = (prefix = "two_moves", header = "duochess two-move cache v1")

encode(v::CachedEval) = (v.score.kind, v.score.value, v.bestmove)
encode(v::TwoMoves) = (v.score.kind, v.score.value, v.best, v.second_score.kind, v.second_score.value, v.second)

function _score(kind, value)
    n = tryparse(Int, value)
    return kind in ("cp", "mate") && n !== nothing ? Score(Symbol(kind), n) : nothing
end

"The result in the fields of a line, or `nothing` when the line is damaged."
function decode(::Type{CachedEval}, f)
    length(f) == 3 || return nothing
    score = _score(f[1], f[2])
    return score === nothing ? nothing : CachedEval(score, String(f[3]))
end
function decode(::Type{TwoMoves}, f)
    length(f) == 6 || return nothing
    score, second = _score(f[1], f[2]), _score(f[4], f[5])
    (score === nothing || second === nothing) && return nothing
    return TwoMoves(String(f[3]), score, String(f[6]), second)
end

mutable struct EvalCache{T}
    path::String
    header::String
    data::Dict{String,T}
    io::Union{IO,Nothing}
    lock::ReentrantLock
    skipped_lines::Int
end

_slug(s) = replace(s, r"[^A-Za-z0-9.]+" => "_")

cache_path(dir::AbstractString, engine_id::AbstractString, limit::SearchLimit, hash_mb::Integer) =
    cache_path(CachedEval, dir, engine_id, limit, hash_mb)
cache_path(T::Type, dir::AbstractString, engine_id::AbstractString, limit::SearchLimit, hash_mb::Integer) =
    joinpath(dir, "$(cache_format(T).prefix)_$(_slug(engine_id))_$(limit_tag(limit))_hash$(hash_mb).tsv")

open_cache(dir::AbstractString, engine_id::AbstractString, limit::SearchLimit, hash_mb::Integer) =
    open_cache(CachedEval, dir, engine_id, limit, hash_mb)

function open_cache(T::Type, dir::AbstractString, engine_id::AbstractString, limit::SearchLimit, hash_mb::Integer)
    mkpath(dir)
    path = cache_path(T, dir, engine_id, limit, hash_mb)
    header = "# $(cache_format(T).header) | engine=$engine_id | limit=$(limit_tag(limit)) | hash=$hash_mb"
    data = Dict{String,T}()
    skipped = 0
    if isfile(path)
        lines = readlines(path)
        (isempty(lines) || lines[1] == header) ||
            error("$path: header $(repr(lines[1])) does not match $(repr(header))")
        for line in Iterators.drop(lines, 1)
            parts = split(line, '\t')
            value = decode(T, view(parts, 2:length(parts)))
            if value === nothing
                skipped += 1     # e.g. a line cut short by a crash; it is simply recomputed
            else
                data[String(parts[1])] = value
            end
        end
    end
    ends_mid_line = isfile(path) && filesize(path) > 0 &&
                    open(f -> (seekend(f); skip(f, -1); read(f, UInt8) != UInt8('\n')), path)
    io = open(path, "a")
    filesize(path) == 0 && println(io, header)
    ends_mid_line && println(io)      # never glue new rows onto a truncated one
    flush(io)
    return EvalCache{T}(path, header, data, io, ReentrantLock(), skipped)
end

Base.haskey(c::EvalCache, epd::AbstractString) = haskey(c.data, epd)
Base.getindex(c::EvalCache, epd::AbstractString) = c.data[epd]
Base.length(c::EvalCache) = length(c.data)

store!(c::EvalCache{CachedEval}, epd::AbstractString, score::Score, bestmove::AbstractString) =
    store!(c, epd, CachedEval(score, String(bestmove)))

function store!(c::EvalCache{T}, epd::AbstractString, value::T) where {T}
    lock(c.lock) do
        c.data[String(epd)] = value
        println(c.io, join((epd, encode(value)...), '\t'))
        flush(c.io)
    end
end

function Base.close(c::EvalCache)
    c.io === nothing || close(c.io)
    c.io = nothing
end
