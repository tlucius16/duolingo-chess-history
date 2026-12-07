# Reading data/raw/{matchId}.json envelopes written by the Python exporter.

const ENVELOPE_VERSION = 1

struct GameRecord
    match_id::String
    player_color::String                 # "white" | "black"
    outcome::String                      # Duolingo's raw value
    result::String                       # PGN result via config/duolingo.json
    opponent::Union{String,Missing}      # name; bots: "Duolingo bot <model id>"
    opponent_type::Union{String,Missing} # summary.opponentType: "bot" | "pvp"
    opponent_id::Union{String,Missing}   # detail.opponentId (a bot's model id)
    timestamp::Union{DateTime,Missing}
    timestamp_field::Union{String,Missing}
    end_condition::Union{String,Missing}
    replay::Replay
end

struct DataError <: Exception
    errors::Vector{Pair{String,String}}
end
function Base.showerror(io::IO, e::DataError)
    println(io, "DataError: $(length(e.errors)) match(es) do not fit the assumptions:")
    for (id, msg) in first(e.errors, 25)
        println(io, "  - $id: $msg")
    end
    length(e.errors) > 25 && println(io, "  ... and $(length(e.errors) - 25) more")
end

_nonempty(x) = x isa AbstractString && !isempty(strip(x)) ? String(strip(x)) : missing
_object(x) = x isa AbstractDict ? x : Dict{Symbol,Any}()

"""
    result_implied_by_summary(result, user_color) -> PGN result or nothing

The match list states every result from the player's side (`result` is
"win"/"loss"/"draw", `userColor` the player's colour).
"""
function result_implied_by_summary(result, user_color)
    isequal(result, "draw") && return "1/2-1/2"
    if (isequal(result, "win") || isequal(result, "loss")) && (isequal(user_color, "white") || isequal(user_color, "black"))
        white_won = isequal(result, "win") == isequal(user_color, "white")
        return white_won ? "1-0" : "0-1"
    end
    return nothing
end

"Bots have no name: they are named by their model id."
function opponent_display_name(name, opponent_type, opponent_id)
    name === missing || return name
    (isequal(opponent_type, "bot") && opponent_id !== missing) && return "Duolingo bot $opponent_id"
    return missing
end

"""
    game_from_envelope(envelope, mapping) -> GameRecord

Throws `MoveError`/`OutcomeError`/`ErrorException` when the envelope does not
fit the schema assumptions or the outcome mapping.
"""
function game_from_envelope(env, mapping::Mapping)
    get(env, :envelope_version, nothing) == ENVELOPE_VERSION ||
        error("not a version-$ENVELOPE_VERSION envelope")
    match = get_path(env, "detail.match")
    match isa AbstractDict || error("no detail.match object")
    color = get(match, :playerColor, nothing)
    color in mapping.player_colors ||
        error("playerColor is $(repr(color)), expected one of $(mapping.player_colors)")
    history = get(match, :moveHistory, nothing)
    history isa AbstractVector || error("moveHistory is $(typeof(history)), expected an array")

    replay = replay_uci(history)
    outcome = get(match, :outcome, MISSING_FIELD)
    result = outcome_to_result(outcome, mapping)
    implied = result_implied_by_board(replay.boards[end])
    if implied !== nothing && implied != result
        throw(OutcomeError("mapped result $result contradicts the final position (so $implied); " *
                           "the outcome mapping in config/duolingo.json is probably wrong"))
    end

    summary = _object(get(env, :summary, nothing))
    user_color = get(summary, :userColor, nothing)
    if user_color !== nothing && user_color != color
        throw(OutcomeError("match list says userColor $(repr(user_color)) but the match says playerColor $(repr(color))"))
    end
    listed = result_implied_by_summary(get(summary, :result, nothing), user_color)
    if listed !== nothing && listed != result
        throw(OutcomeError("mapped result $result contradicts the match list's result " *
                           "$(repr(summary[:result])) as $user_color (so $listed); the outcome mapping is probably wrong"))
    end

    opponent_type = _nonempty(get(summary, :opponentType, nothing))
    opponent_id = coalesce(_nonempty(get(_object(get(env, :detail, nothing)), :opponentId, nothing)),
                           _nonempty(get(summary, :opponentId, nothing)))
    name = coalesce(_nonempty(get(summary, :opponentName, nothing)), _nonempty(get(match, :opponentName, nothing)))
    ts, field = extract_timestamp(env, mapping.timestamp_fields)

    return GameRecord(
        String(string(env[:matchId])), String(color), String(outcome), result,
        opponent_display_name(name, opponent_type, opponent_id), opponent_type, opponent_id,
        something(ts, missing), something(field, missing),
        _nonempty(get(match, :endCondition, nothing)), replay,
    )
end

"""
    load_games(raw_dir, mapping; allow_errors=false) -> (games, errors)

Reads every envelope. Unless `allow_errors`, any bad match throws a
`DataError` listing all of them (nothing is guessed).
"""
function load_games(raw_dir::AbstractString, mapping::Mapping; allow_errors::Bool=false)
    isdir(raw_dir) || error("No raw data directory at $raw_dir; run `python exporter/cli.py export` first.")
    games = GameRecord[]
    errors = Pair{String,String}[]
    for file in sort(filter(f -> endswith(f, ".json"), readdir(raw_dir; join=true)))
        id = splitext(basename(file))[1]
        try
            push!(games, game_from_envelope(JSON3.read(read(file, String)), mapping))
        catch err
            err isa InterruptException && rethrow()
            push!(errors, id => sprint(showerror, err))
        end
    end
    (!isempty(errors) && !allow_errors) && throw(DataError(errors))
    return games, errors
end

"""
Match ids in chronological order according to the newest match-list snapshot
(data/history/*.json lists newest first). Used only when no timestamps exist.
"""
function history_order(data_dir::AbstractString)
    dir = joinpath(data_dir, "history")
    isdir(dir) || return Dict{String,Int}()
    snaps = sort(filter(f -> endswith(f, ".json"), readdir(dir; join=true)))
    isempty(snaps) && return Dict{String,Int}()
    listing = get(JSON3.read(read(last(snaps), String)), :matchHistory, [])
    ids = [string(entry[:matchId]) for entry in listing]
    n = length(ids)
    return Dict(id => n - i + 1 for (i, id) in enumerate(ids))
end
