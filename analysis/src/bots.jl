# Duolingo bots have no rating in the API. Their level is read from the model
# id (detail.opponentId) with the bot_levels rules in config/duolingo.json.

const OTHER_BOTS = "Other bots"

"""
    bot_level(id, rules) -> (family, level, noise)

The first rule whose pattern matches `id` gives the family, its `level` group
and its optional `noise` group. Ids that match no rule, or bots without an id,
are `$(repr(OTHER_BOTS))` with no level.
"""
function bot_level(id, rules::Vector{BotRule})
    none = (family = OTHER_BOTS, level = missing, noise = missing)
    id isa AbstractString || return none
    for rule in rules
        m = match(rule.pattern, id)
        m === nothing && continue
        noise = "noise" in keys(m) ? m[:noise] : nothing
        return (family = rule.family, level = parse(Int, m[:level]),
                noise = noise === nothing ? missing : parse(Float64, noise))
    end
    return none
end

"Adds bot_family, bot_level and bot_noise (missing for games against people)."
function add_bot_levels!(games::DataFrame, rules::Vector{BotRule})
    parsed = [isequal(t, "bot") ? bot_level(b, rules) : (family = missing, level = missing, noise = missing)
              for (t, b) in zip(games.opponent_type, games.opponent_bot)]
    games.bot_family = Union{Missing,String}[p.family for p in parsed]
    games.bot_level = Union{Missing,Int}[p.level for p in parsed]
    games.bot_noise = Union{Missing,Float64}[p.noise for p in parsed]
    return games
end

"""
Results against bots per family and level, in config order and by level.
`bot_acpl_mean` is how well the bots actually played (Stockfish), the one
measure that compares across families.
"""
function results_by_bot_level(games::DataFrame, rules::Vector{BotRule})
    bots = games[isequal.(games.opponent_type, "bot"), :]
    nrow(bots) == 0 && return DataFrame(bot_family = String[], bot_level = Union{Missing,Int}[], games = Int[],
        wins = Int[], draws = Int[], losses = Int[], score_pct = Float64[],
        player_acpl_mean = Union{Missing,Float64}[], player_accuracy_mean = Union{Missing,Float64}[],
        bot_acpl_mean = Union{Missing,Float64}[], bot_accuracy_mean = Union{Missing,Float64}[])
    df = combine(groupby(bots, [:bot_family, :bot_level])) do sub
        merge(_results(sub), (bot_acpl_mean = mean_or_missing(sub.opponent_acpl),
                              bot_accuracy_mean = mean_or_missing(sub.opponent_accuracy)))
    end
    rank = Dict(r.family => i for (i, r) in reverse(collect(enumerate(rules))))
    df.family_rank = [get(rank, f, length(rules) + 1) for f in df.bot_family]
    sort!(df, [:family_rank, :bot_level])
    return select!(df, Not(:family_rank))
end
