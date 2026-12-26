# Orchestration: raw JSON -> engine evals (cached) -> tidy tables -> plots.

Base.@kwdef struct Options
    data_dir::String = joinpath(REPO_ROOT, "data")
    out_dir::String = ""                     # default: <data_dir>/analysis
    cache_dir::String = ""                   # default: <data_dir>/cache
    engine::Any = get(ENV, "STOCKFISH_PATH", "stockfish")   # path or Cmd
    nodes::Union{Int,Nothing} = 100_000
    depth::Union{Int,Nothing} = nothing
    engines::Int = max(1, min(4, Sys.CPU_THREADS - 1))
    hash_mb::Int = 16
    allow_errors::Bool = false
    plots::Bool = true
    mapping_path::String = DEFAULT_MAPPING
    openings_path::String = DEFAULT_OPENINGS
    labels_path::String = DEFAULT_LABELS
    quiet::Bool = false
end

out_dir(o::Options) = isempty(o.out_dir) ? joinpath(o.data_dir, "analysis") : o.out_dir
cache_dir(o::Options) = isempty(o.cache_dir) ? joinpath(o.data_dir, "cache") : o.cache_dir
search_limit(o::Options) = o.depth !== nothing ? SearchLimit(depth=o.depth) : SearchLimit(nodes=o.nodes)
"Two moves share the budget, so they get twice as much."
two_moves_limit(o::Options) = o.depth !== nothing ? SearchLimit(depth=o.depth) : SearchLimit(nodes=2 * o.nodes)

search!(::EvalCache{CachedEval}, e::Engine, epd, limit) = CachedEval(analyse(e, epd, limit)...)
search!(::EvalCache{TwoMoves}, e::Engine, epd, limit) = analyse_two(e, epd, limit)
moves_searched(::EvalCache{CachedEval}) = 1
moves_searched(::EvalCache{TwoMoves}) = 2

"""
Search the positions of `needed` that the cache does not have yet, on several
engine processes (the first one already started), storing each result as soon
as it arrives.
"""
function fill_cache!(cache::EvalCache, needed::Vector{String}, first_engine::Engine, limit::SearchLimit, o::Options, say)
    cache.skipped_lines > 0 && @warn "Ignored $(cache.skipped_lines) malformed line(s) in $(cache.path); they will be recomputed."
    todo = filter(e -> !haskey(cache, e), needed)
    say("$(length(needed)) distinct positions, $(length(needed) - length(todo)) already cached.")
    isempty(todo) && return
    engines = [first_engine]
    failed = Ref(false)
    try
        for _ in 2:min(o.engines, length(todo))
            e = start_engine(o.engine; hash_mb=o.hash_mb)
            e.id == first_engine.id || error("engine processes report different ids: $(e.id) vs $(first_engine.id)")
            push!(engines, e)
        end
        foreach(e -> set_moves!(e, moves_searched(cache)), engines)
        say("Evaluating $(length(todo)) new positions ($(limit_tag(limit)), $(length(engines)) engine process(es))...")
        queue = Channel{String}(length(todo))
        foreach(p -> put!(queue, p), todo)
        close(queue)
        done, t0 = Ref(0), time()
        @sync for e in engines
            @async try
                for p in queue
                    failed[] && break
                    store!(cache, p, search!(cache, e, p, limit))
                    done[] += 1
                    if done[] % 250 == 0 || done[] == length(todo)
                        rate = done[] / max(time() - t0, 1e-9)
                        eta = (length(todo) - done[]) / rate
                        say(@sprintf("  %d/%d positions, %.1f/s, ~%.0f min left", done[], length(todo), rate, eta / 60))
                    end
                end
            catch
                failed[] = true
                rethrow()
            end
        end
    finally
        foreach(stop_engine, engines[2:end])
    end
end

"Chronological order: by timestamp, then by match-list position, then id."
function add_sequence!(games::DataFrame, data_dir::AbstractString)
    order_in_list = history_order(data_dir)
    key = [(ismissing(t) ? (1, DateTime(0)) : (0, t), get(order_in_list, id, typemax(Int)), id)
           for (t, id) in zip(games.timestamp, games.match_id)]
    perm = sortperm(key)
    games.sequence = zeros(Int, nrow(games))
    games.sequence[perm] = 1:nrow(games)
    return sort!(games, :sequence)
end

function write_table(df::DataFrame, path_noext::AbstractString; arrow::Bool=true)
    CSV.write(path_noext * ".csv", df)
    arrow && Arrow.write(path_noext * ".arrow", df)
end

"""
    run_analysis(options) -> NamedTuple of DataFrames

Reads data/raw, evaluates every position with the engine (reusing the cache),
and writes tidy CSV/Arrow tables and PNG plots to `<data_dir>/analysis`.
"""
function run_analysis(o::Options=Options())
    say = o.quiet ? (_...) -> nothing : (msg -> println(msg))
    mapping = load_mapping(o.mapping_path)
    mapping.outcome_verified || @warn "The outcome->result mapping in config/duolingo.json is not marked verified; run `python exporter/cli.py survey` and check it before trusting the results."

    games, errors = load_games(joinpath(o.data_dir, "raw"), mapping; allow_errors=o.allow_errors)
    isempty(errors) || @warn "Skipped $(length(errors)) match(es) because of allow_errors" errors
    isempty(games) && error("No games found in $(joinpath(o.data_dir, "raw")).")
    say("Loaded $(length(games)) games.")

    rules = load_label_rules(o.labels_path)
    book = load_openings(o.openings_path)
    epds = [epd.(g.replay.boards) for g in games]
    needed, choices = String[], String[]       # positions to evaluate; those where a second move matters
    for (g, es) in zip(games, epds)
        known = book_plies(book, es)
        for (i, (b, e)) in enumerate(zip(g.replay.boards, es))
            terminal_score(b) === nothing || continue
            push!(needed, e)
            i > known && length(moves(b)) > 1 && push!(choices, e)
        end
    end

    engine = start_engine(o.engine; hash_mb=o.hash_mb)
    id = engine.id
    cache, pairs = try
        say("Engine: $id. Cache: $(cache_dir(o)).")
        map(((CachedEval, search_limit(o), needed), (TwoMoves, two_moves_limit(o), choices))) do (T, limit, positions)
            say(T === CachedEval ? "Evaluations:" : "The two best moves of each position, for the labels:")
            c = open_cache(T, cache_dir(o), id, limit, o.hash_mb)
            try
                fill_cache!(c, unique(positions), engine, limit, o, say)
            finally
                close(c)
            end
            c
        end
    finally
        stop_engine(engine)
    end

    move_rows, game_rows = NamedTuple[], NamedTuple[]
    for (g, es) in zip(games, epds)
        rows, grow = game_tables(g, es, e -> cache[e], e -> get(pairs.data, e, nothing), book, rules)
        append!(move_rows, rows)
        push!(game_rows, grow)
    end
    games_df = add_bot_levels!(add_sequence!(DataFrame(game_rows), o.data_dir), mapping.bot_levels)
    moves_df = DataFrame(move_rows)
    phase_df = summary_by_phase(moves_df, rules.ids)
    color_df = results_by_color(games_df)
    family_df = results_by(games_df, [:opening_family])
    opening_df = results_by(games_df, [:eco, :opening])
    opponent_df = results_by(games_df, [:opponent_type])
    bot_level_df = results_by_bot_level(games_df, mapping.bot_levels)
    trend_df = trend_table(games_df, moves_df, rules.ids)

    dir = mkpath(out_dir(o))
    write_table(games_df, joinpath(dir, "games"))
    write_table(moves_df, joinpath(dir, "moves"))
    write_table(phase_df, joinpath(dir, "summary_by_phase"); arrow=false)
    write_table(color_df, joinpath(dir, "results_by_color"); arrow=false)
    write_table(family_df, joinpath(dir, "results_by_opening_family"); arrow=false)
    write_table(opening_df, joinpath(dir, "results_by_opening"); arrow=false)
    write_table(opponent_df, joinpath(dir, "results_by_opponent_type"); arrow=false)
    write_table(bot_level_df, joinpath(dir, "results_by_bot_level"); arrow=false)
    write_table(trend_df, joinpath(dir, "trend"); arrow=false)
    # How the tables were made, for whoever reads them.
    open(joinpath(dir, "analysis.json"), "w") do io
        JSON3.pretty(io, (engine = id, limit = limit_tag(search_limit(o)), limit_two_moves = limit_tag(two_moves_limit(o)),
                          nodes = o.depth === nothing ? o.nodes : nothing, depth = o.depth, eval_cap = CP_CEILING))
    end
    plots = o.plots ? write_plots(dir, games_df, phase_df, color_df, family_df; by_bot_level=bot_level_df) : String[]
    say("Wrote tables$(o.plots ? " and $(length(plots)) plots" : "") to $dir")

    return (games=games_df, moves=moves_df, by_phase=phase_df, by_color=color_df,
            by_opening_family=family_df, by_opening=opening_df, by_opponent_type=opponent_df,
            by_bot_level=bot_level_df,
            trend=trend_df, plots=plots,
            engine_id=id)
end
