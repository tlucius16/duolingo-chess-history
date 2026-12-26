@testset "bot levels from model ids" begin
    rules = D.load_mapping().bot_levels
    @test !isempty(rules)
    # Real ids seen in an export, one or more per family.
    cases = [
        ("stockfish-difficulty-0", "Stockfish difficulty", 0, missing),
        ("stockfish-difficulty-10", "Stockfish difficulty", 10, missing),
        ("neural_v1-difficulty-21", "Neural v1 difficulty", 21, missing),
        ("neural_v2-gamma-duov1-80m-450", "Neural v2", 450, missing),
        ("neural_v2-gamma-duov4-80m-1700", "Neural v2", 1700, missing),
        ("neural_v2-delta-rc1-small-350", "Neural v2 delta", 350, missing),
        ("neural_v2-delta-rc1-large-150", "Neural v2 delta", 150, missing),
        ("noisy_neural_v1-set2-0600-noise-3.0", "Noisy neural v1", 600, 3.0),
        ("noisy_neural_v1-set2-0800-noise-5.0-guard-rails", "Noisy neural v1", 800, 5.0),
        ("noisy_neural_v2-high-700-noise-4.0", "Noisy neural v2", 700, 4.0),
        ("noisy_neural_v2-midrating-900-noise-5.0", "Noisy neural v2", 900, 5.0),
        ("handpicked_noisy_neural_v2-beta-80m-500-noise-2.9", "Noisy neural v2", 500, 2.9),
        ("handpicked_noisy_neural_v2-low-500-noise-3.0", "Noisy neural v2", 500, 3.0),
        ("blended-7-full-guard-rails", "Blended", 7, missing),
    ]
    for (id, family, level, noise) in cases
        @test isequal(D.bot_level(id, rules), (family = family, level = level, noise = noise))
    end
    for id in ("some-new-bot-3", "stockfish-difficulty-x", "", missing, nothing)
        @test isequal(D.bot_level(id, rules), (family = D.OTHER_BOTS, level = missing, noise = missing))
    end

    mktempdir() do dir
        bad = joinpath(dir, "bad.json")
        cfg = JSON3.read(read(D.DEFAULT_MAPPING, String), Dict{String,Any})
        cfg["bot_levels"] = [Dict("family" => "X", "pattern" => raw"^x-(\d+)$")]
        write(bad, JSON3.write(cfg))
        @test_throws ErrorException D.load_mapping(bad)
    end
end

@testset "results by bot level" begin
    rules = D.load_mapping().bot_levels
    games = DataFrame(
        opponent_type = ["bot", "bot", "bot", "bot", "pvp", "bot"],
        opponent_bot = ["stockfish-difficulty-8", "blended-7-full-guard-rails", "stockfish-difficulty-2",
                        "stockfish-difficulty-8", missing, "mystery"],
        player_result = ["win", "loss", "draw", "loss", "win", "win"],
        player_score = [1.0, 0.0, 0.5, 0.0, 1.0, 1.0],
        player_acpl = [50.0, 100.0, 80.0, 70.0, 10.0, 20.0],
        opponent_acpl = [30.0, 60.0, 200.0, 50.0, 90.0, missing],
        player_accuracy = [90.0, 70.0, 75.0, 80.0, 99.0, 95.0],
        opponent_accuracy = [92.0, 85.0, 40.0, 82.0, 60.0, missing],
    )
    D.add_bot_levels!(games, rules)
    @test isequal(games.bot_family, ["Stockfish difficulty", "Blended", "Stockfish difficulty",
                                     "Stockfish difficulty", missing, D.OTHER_BOTS])
    df = D.results_by_bot_level(games, rules)
    @test df.bot_family == ["Stockfish difficulty", "Stockfish difficulty", "Blended", D.OTHER_BOTS]
    @test isequal(df.bot_level, [2, 8, 7, missing])               # config order, then level
    @test df.games == [1, 2, 1, 1] && sum(df.games) == 5          # the person is left out
    @test df[2, :wins] == 1 && df[2, :losses] == 1 && df[2, :score_pct] == 50
    @test df[2, :bot_acpl_mean] == 40 && df[2, :player_acpl_mean] == 60
    @test df[2, :bot_accuracy_mean] == 87 && df[2, :player_accuracy_mean] == 85
    @test ismissing(df[4, :bot_acpl_mean]) && ismissing(df[4, :bot_accuracy_mean])

    empty = D.results_by_bot_level(games[games.opponent_type .== "pvp", :], rules)
    @test nrow(empty) == 0 && names(empty) == names(df)

    mktempdir() do dir
        @test D._level_list([0, 10]) == "levels 0, 10"
        @test D._level_list([450, 400, 500, 1800]) == "4 other levels, 400-1800"
        @test D._level_list([missing]) == "other games"
        many = DataFrame(bot_family = vcat(fill("Stockfish difficulty", 3), "Blended"), bot_level = [1, 5, 9, 7],
                         games = [1, 4, 2, 3], wins = [1, 3, 0, 1], draws = [0, 0, 1, 0], losses = [0, 1, 1, 2])
        path = D.plot_results_by_bot_level(many, joinpath(dir, "levels.png"))
        @test isfile(path) && filesize(path) > 10_000
        @test D.plot_results_by_bot_level(many[1:0, :], joinpath(dir, "none.png")) === nothing
    end
end
