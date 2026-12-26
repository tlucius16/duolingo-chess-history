@testset "scores and centipawn loss" begin
    @test D.stm_cp(D.Score(:cp, 35)) == 35
    @test D.stm_cp(D.Score(:mate, 2)) == D.MATE_CP - 2
    @test D.stm_cp(D.Score(:mate, -3)) == -D.MATE_CP + 3
    @test D.stm_cp(D.Score(:mate, 0)) == -D.MATE_CP              # side to move is mated
    @test D.white_cp(D.Score(:cp, 35), BLACK) == -35
    @test D.capped(5000) == 1000 && D.capped(-5000) == -1000
    @test D.winning_chances(0) == 0
    @test D.winning_chances(300) ≈ -D.winning_chances(-300)
    @test D.winning_chances(10^6) == D.winning_chances(1000)
    @test D.terminal_score(D.replay_uci(uci_of(:fools_mate)).boards[end]) == D.Score(:mate, 0)
    @test D.terminal_score(D.replay_uci(uci_of(:loyd_stalemate)).boards[end]) == D.Score(:cp, 0)
    @test D.terminal_score(startboard()) === nothing
    @test D.player_result("1-0", "white") == "win"
    @test D.player_result("1-0", "black") == "loss"
    @test D.player_result("0-1", "black") == "win"
    @test D.player_result("1/2-1/2", "black") == "draw"
end

@testset "game metrics from known evals" begin
    m = D.load_mapping()
    g = only(filter(x -> x.match_id == "synthetic-fools", first(D.load_games(joinpath(TESTDATA, "raw"), m))))
    epds = D.epd.(g.replay.boards)
    # White POV evals before each move: 1.f3 drops 20 -> -60, 1...e5 keeps it, 2.g4?? allows mate.
    stm_scores = Dict(epds[1] => D.Score(:cp, 20), epds[2] => D.Score(:cp, 60),
                      epds[3] => D.Score(:cp, -60), epds[4] => D.Score(:mate, 1))
    book = D.load_openings()
    rows, grow = D.game_tables(g, epds, e -> D.CachedEval(stm_scores[e], "e2e4"), _ -> nothing, book, D.load_label_rules())
    @test [r.eval_before_cp for r in rows] == [20, -60, -60, -1000]
    @test [r.eval_after_cp for r in rows] == [-60, -60, -1000, -1000]
    @test [r.cpl for r in rows] == [80, 0, 940, 0]
    @test [r.points_lost for r in rows] == [0.0734, 0.0, 0.4204, 0.0]        # 0.518 -> 0.445; 0.445 -> 0.025
    @test [r.rating for r in rows] == ["inaccuracy", "best", "blunder", "best"]
    @test [r.label for r in rows] == ["book", "book", "blunder", "book"]     # Fool's Mate is a named line; its blunder is still one
    @test [r.is_player for r in rows] == [true, false, true, false]      # player is white
    @test rows[4].mate_before == -1                                        # black mates in 1
    @test grow.player_acpl == (80 + 940) / 2 && grow.opponent_acpl == 0
    # 20 -> -60 costs 7.3 % of winning chances, -60 -> -1000 costs 42 %; Black loses nothing.
    @test D.move_accuracy(D.win_percent(20), D.win_percent(-60)) ≈ 72.7 atol = 0.1
    @test D.move_accuracy(D.win_percent(-60), D.win_percent(-1000)) ≈ 14.4 atol = 0.1
    @test 14.4 < grow.player_accuracy < 72.7 && grow.opponent_accuracy == 100
    @test grow.player_accuracy_opening == grow.player_accuracy && ismissing(grow.player_accuracy_endgame)
    @test grow.opponent_accuracy_opening == 100 && ismissing(grow.opponent_accuracy_middlegame)
    @test grow.player_result == "loss" && grow.final_position == "checkmate"
    @test grow.player_blunder == 1 && grow.player_book == 1 && grow.opponent_book == 2
    @test grow.opening_family == "Barnes Opening"
end

@testset "end to end with the fake engine" begin
    mktempdir() do dir
        cp(joinpath(TESTDATA, "raw"), joinpath(dir, "raw"))
        opts = D.Options(data_dir=dir, engine=FAKE_ENGINE, nodes=1000, engines=2, quiet=true)
        r = run_analysis(opts)
        @test nrow(r.games) == 5
        @test nrow(r.moves) == sum(length(g[:uci]) for g in values(GAMES))
        @test r.games.match_id == ["synthetic-opera", "synthetic-fools", "synthetic-stalemate",
                                   "synthetic-castle", "synthetic-promo"]          # chronological
        @test r.games.sequence == 1:5
        @test all(r.moves.cpl .>= 0)
        ids = D.load_label_rules().ids
        @test issubset(Set(r.moves.label), Set(ids)) && issubset(Set(r.moves.rating), Set(ids))
        # every move has exactly one label, so the counts of a game add up to its moves
        @test all(sum(row["player_$id"] + row["opponent_$id"] for id in ids) == row.plies for row in eachrow(r.games))
        @test all(sum(row["$(id)_per100"] for id in ids) ≈ 100 for row in eachrow(r.by_phase) if row.moves > 0)
        @test JSON3.read(read(joinpath(dir, "analysis", "analysis.json"), String)).nodes == 1000
        @test r.moves.is_player == (r.moves.mover .== [only(r.games.player_color[r.games.match_id .== id]) for id in r.moves.match_id])
        @test r.games.player_result == ["win", "loss", "draw", "loss", "win"]
        @test r.by_color.games == [3, 2, 5]
        @test nrow(r.by_phase) == 8
        @test all(0 .<= r.games.player_accuracy .<= 100) && all(0 .<= r.games.opponent_accuracy .<= 100)
        @test r.by_color.player_accuracy_mean[3] ≈ sum(r.games.player_accuracy) / 5
        @test sum(r.by_opening_family.games) == 5
        @test r.trend.grouping == fill("month", 5)
        @test all(sum(row["$(id)_per100"] for id in ids) ≈ 100 for row in eachrow(r.trend))
        # evals are exactly what the engine returned for "<epd> 0 1"
        row = r.moves[(r.moves.match_id .== "synthetic-castle") .& (r.moves.ply .== 3), :][1, :]
        @test row.eval_before_cp == D.capped(fake_cp(row.epd_before * " 0 1"))   # white to move
        out = joinpath(dir, "analysis")
        for f in ("games.csv", "games.arrow", "moves.csv", "moves.arrow", "summary_by_phase.csv",
                  "results_by_color.csv", "results_by_opening_family.csv", "results_by_opening.csv", "results_by_opponent_type.csv", "results_by_bot_level.csv", "trend.csv")
            @test isfile(joinpath(out, f))
        end
        @test length(r.plots) == 6 && all(p -> filesize(p) > 10_000, r.plots)
        @test isequal(r.games.bot_family, ["Stockfish difficulty", missing, missing, missing, "Noisy neural v2"])
        @test isequal(r.games.bot_level, [5, missing, missing, missing, 700])
        @test r.by_bot_level.bot_family == ["Stockfish difficulty", "Noisy neural v2"]   # config order
        @test r.by_bot_level.games == [1, 1] && r.by_bot_level.wins == [1, 1]
        # read bytes, not mmap: a mapped file cannot be overwritten on Windows by the second run
        @test nrow(DataFrame(Arrow.Table(read(joinpath(out, "moves.arrow"))))) == nrow(r.moves)

        # The notebook tests read committed tables; they must look like the ones written now.
        for (file, table) in (("games.csv", r.games), ("moves.csv", r.moves), ("results_by_bot_level.csv", r.by_bot_level))
            @test names(CSV.read(joinpath(TESTDATA, "analysis", file), DataFrame)) == names(table)
        end

        # Second run: everything comes from the cache, results identical.
        cache_files = filter(endswith(".tsv"), readdir(joinpath(dir, "cache"); join=true))
        lines_before = countlines.(cache_files)
        @test length(cache_files) == 2 && all(>(1), lines_before)
        r2 = run_analysis(D.Options(data_dir=dir, engine=FAKE_ENGINE, nodes=1000, engines=2, quiet=true, plots=false))
        @test countlines.(cache_files) == lines_before
        @test isequal(r2.moves, r.moves) && isequal(r2.games, r.games)
    end
end

@testset "trend falls back to list order without timestamps" begin
    mktempdir() do dir
        mkpath(joinpath(dir, "raw"))
        for f in readdir(joinpath(TESTDATA, "raw"))
            txt = replace(read(joinpath(TESTDATA, "raw", f), String), r"\"moveTimestamps\": \[[^\]]*\]" => "\"noTimestamps\": []")
            write(joinpath(dir, "raw", f), txt)
        end
        mkpath(joinpath(dir, "history"))   # newest first, as the match list is
        write(joinpath(dir, "history", "20260101T000000Z.json"),
              """{"matchHistory": [{"matchId": "synthetic-promo"}, {"matchId": "synthetic-castle"}, {"matchId": "synthetic-stalemate"}, {"matchId": "synthetic-fools"}, {"matchId": "synthetic-opera"}]}""")
        r = run_analysis(D.Options(data_dir=dir, engine=FAKE_ENGINE, nodes=1000, engines=1, quiet=true))
        @test all(ismissing, r.games.timestamp)
        @test !any(occursin("moveTimestamps", read(joinpath(dir, "raw", f), String)) for f in readdir(joinpath(dir, "raw")))
        @test r.games.match_id[1] == "synthetic-opera" && r.games.match_id[end] == "synthetic-promo"
        @test r.trend.grouping == ["list order"] && r.trend.games == [5]
        @test length(r.plots) == 6
    end
end
