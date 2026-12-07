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
    quiet::Bool = false
end

out_dir(o::Options) = isempty(o.out_dir) ? joinpath(o.data_dir, "analysis") : o.out_dir
cache_dir(o::Options) = isempty(o.cache_dir) ? joinpath(o.data_dir, "cache") : o.cache_dir
search_limit(o::Options) = o.depth !== nothing ? SearchLimit(depth=o.depth) : SearchLimit(nodes=o.nodes)

"""
Evaluate `todo` positions on `n` engine processes (first one already started),
storing each result in the cache as soon as it arrives.
"""
function evaluate_positions!(cache::EvalCache, todo::Vector{String}, first_engine::Engine, o::Options, say)
    isempty(todo) && return
    limit = search_limit(o)
    engines = [first_engine]
    failed = Ref(false)
    try
        for _ in 2:min(o.engines, length(todo))
            e = start_engine(o.engine; hash_mb=o.hash_mb)
            e.id == first_engine.id || error("engine processes report different ids: $(e.id) vs $(first_engine.id)")
            push!(engines, e)
        end
        say("Evaluating $(length(todo)) new positions ($(limit_tag(limit)), $(length(engines)) engine process(es))...")
        queue = Channel{String}(length(todo))
        foreach(p -> put!(queue, p), todo)
        close(queue)
        done, t0 = Ref(0), time()
        @sync for e in engines
            @async try
                for p in queue
                    failed[] && break
                    score, best = analyse(e, p, limit)
                    store!(cache, p, score, best)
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

    epds = [epd.(g.replay.boards) for g in games]
    needed = String[]
    for (g, es) in zip(games, epds), (b, e) in zip(g.replay.boards, es)
        terminal_score(b) === nothing && push!(needed, e)
    end
    needed = unique(needed)

    engine = start_engine(o.engine; hash_mb=o.hash_mb)
    cache = try
        open_cache(cache_dir(o), engine.id, search_limit(o), o.hash_mb)
    catch
        stop_engine(engine)
        rethrow()
    end
    try
        say("Engine: $(engine.id). Cache: $(cache.path) ($(length(cache)) positions).")
        cache.skipped_lines > 0 && @warn "Ignored $(cache.skipped_lines) malformed cache line(s); they will be recomputed."
        todo = filter(e -> !haskey(cache, e), needed)
        say("$(length(needed)) distinct positions, $(length(needed) - length(todo)) already cached.")
        evaluate_positions!(cache, todo, engine, o, say)
    finally
        stop_engine(engine)
        close(cache)
    end

    book = load_openings(o.openings_path)
    move_rows, game_rows = NamedTuple[], NamedTuple[]
    for (g, es) in zip(games, epds)
        rows, grow = game_tables(g, es, e -> cache[e], book)
        append!(move_rows, rows)
        push!(game_rows, grow)
    end
    games_df = add_bot_levels!(add_sequence!(DataFrame(game_rows), o.data_dir), mapping.bot_levels)
    moves_df = DataFrame(move_rows)
    phase_df = summary_by_phase(moves_df)
    color_df = results_by_color(games_df)
    family_df = results_by(games_df, [:opening_family])
    opening_df = results_by(games_df, [:eco, :opening])
    opponent_df = results_by(games_df, [:opponent_type])
    bot_level_df = results_by_bot_level(games_df, mapping.bot_levels)
    trend_df = trend_table(games_df, moves_df)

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
    plots = o.plots ? write_plots(dir, games_df, phase_df, color_df, family_df; by_bot_level=bot_level_df) : String[]
    say("Wrote tables$(o.plots ? " and $(length(plots)) plots" : "") to $dir")

    return (games=games_df, moves=moves_df, by_phase=phase_df, by_color=color_df,
            by_opening_family=family_df, by_opening=opening_df, by_opponent_type=opponent_df,
            by_bot_level=bot_level_df,
            trend=trend_df, plots=plots,
            engine_id=engine.id)
end
