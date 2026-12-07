@testset "UCI parsing agrees with python-chess" begin
    for (name, g) in pairs(GAMES)
        r = D.replay_uci(uci_of(name))
        @test r.san == collect(String, g[:san])
        @test length(r.boards) == length(g[:uci]) + 1
        # every position, including en passant fields, matches python-chess's EPD
        @test [D.epd(b) for b in r.boards] == epd4.(collect(String, g[:fens]))
    end
    @test "O-O-O" in D.replay_uci(uci_of(:opera)).san
    san = D.replay_uci(uci_of(:en_passant_castle)).san
    @test "exd6" in san && count(==("O-O"), san) == 2
    san = D.replay_uci(uci_of(:promotions)).san
    @test "bxa8=Q" in san && "hxg8=N" in san
    @test ischeckmate(D.replay_uci(uci_of(:opera)).boards[end])
    @test isstalemate(D.replay_uci(uci_of(:loyd_stalemate)).boards[end])
    @test fen.(D.replay_uci(String[]).boards) == [fen(startboard())]   # Board has no structural ==
end

@testset "UCI parsing rejects bad moves" begin
    promo_prefix = ["a2a4", "b7b5", "a4b5", "a7a6", "b5a6", "c8b7", "a6b7", "b8c6"]
    castle_prefix = ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6"]
    cases = [
        (["e2e5"], 1, "illegal"),
        (["e2e4", "e2e4"], 2, "illegal"),
        (["e7e5"], 1, "illegal"),
        (["E2E4"], 1, "not a UCI"),
        (["e2-e4"], 1, "not a UCI"),
        (["0000"], 1, "not a UCI"),
        ([castle_prefix; "e1h1"], 7, "illegal"),
        (Any[42], 1, "not a UCI"),
        ([promo_prefix; "b7a8Q"], 9, "not a UCI"),
        ([promo_prefix; "b7a8"], 9, "illegal"),
        ([promo_prefix; "b7a8k"], 9, "not a UCI"),
    ]
    for (moves, ply, reason) in cases
        err = try
            D.replay_uci(moves); nothing
        catch e
            e
        end
        @test err isa D.MoveError
        @test err.ply == ply && occursin(reason, err.reason)
    end
    @test D.replay_uci([castle_prefix; "e1g1"]).san[end] == "O-O"
end

@testset "EPD en passant field" begin
    @test D.epd(domove(startboard(), "e4")) == "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq -"
    @test D.epd(fromfen("rnbqkbnr/ppp1pppp/8/8/3pP3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 3")) ==
          "rnbqkbnr/ppp1pppp/8/8/3pP3/8/PPPP1PPP/RNBQKBNR b KQkq e3"
    # the capture would expose the king along the rank: python-chess writes "-"
    @test D.epd(fromfen("8/8/8/KPp4r/8/8/8/7k w - c6 0 2")) == "8/8/8/KPp4r/8/8/8/7k w - -"
end

@testset "outcome -> result mapping (shared config)" begin
    m = D.load_mapping()
    @test m.outcome_verified == false   # flip only after `survey` on real data
    @test D.outcome_to_result("white", m) == "1-0"
    @test D.outcome_to_result("black", m) == "0-1"
    @test D.outcome_to_result("draw", m) == "1/2-1/2"
    for bad in ("win", "WHITE", "White", "", "loss", "aborted", "1-0")
        @test_throws D.OutcomeError D.outcome_to_result(bad, m)
    end
    for bad in (nothing, 1, true, Dict("winner" => "white"), ["white"], D.MISSING_FIELD)
        @test_throws D.OutcomeError D.outcome_to_result(bad, m)
    end
end

@testset "timestamps (same rules as the exporter)" begin
    t = DateTime(2025, 1, 1, 10)
    for v in (1735725600, 1735725600000, 1735725600000000, 1735725600.0, "1735725600000",
              "2025-01-01T10:00:00Z", "2025-01-01T10:00:00+00:00", "2025-01-01T11:00:00+01:00",
              "2025-01-01T10:00:00", "2025-01-01T10:00:00.000Z")
        @test D.parse_timestamp(v) == t
    end
    @test D.parse_timestamp("2025-01-01") == DateTime(2025, 1, 1)
    for v in (nothing, true, 0, 42, 1500, "", "soon", "2025-13-01", 10^20, -5, D.MISSING_FIELD)
        @test D.parse_timestamp(v) === nothing
    end
    env = JSON3.read("""{"summary": {"createdAt": "2024-05-05T00:00:00Z"}, "detail": {"match": {"startTime": "x", "endTime": 1735725600}}}""")
    @test D.extract_timestamp(env, ["detail.match.startTime", "detail.match.endTime"]) == (t, "detail.match.endTime")
    @test D.extract_timestamp(env, ["summary.createdAt"]) == (DateTime(2024, 5, 5), "summary.createdAt")
    @test D.extract_timestamp(env, ["detail.match.nope"]) == (nothing, nothing)
end

@testset "raw envelopes" begin
    m = D.load_mapping()
    games, errors = D.load_games(joinpath(TESTDATA, "raw"), m)
    @test isempty(errors) && length(games) == 5
    byid = Dict(g.match_id => g for g in games)
    @test byid["synthetic-fools"].result == "0-1"
    @test byid["synthetic-opera"].opponent == "Bot Oscar"
    @test byid["synthetic-stalemate"].opponent === missing
    @test byid["synthetic-opera"].timestamp == DateTime(2025, 1, 1, 10)

    mktempdir() do dir
        cp(joinpath(TESTDATA, "raw"), joinpath(dir, "raw"))
        path = joinpath(dir, "raw", "synthetic-fools.json")
        write(path, replace(read(path, String), "\"outcome\": \"black\"" => "\"outcome\": \"white\""))
        err = try D.load_games(joinpath(dir, "raw"), m); nothing catch e; e end
        @test err isa D.DataError
        @test occursin("contradicts", only(err.errors).second)
        write(path, replace(read(path, String), "\"outcome\": \"white\"" => "\"outcome\": \"victory\""))
        games2, errors2 = D.load_games(joinpath(dir, "raw"), m; allow_errors=true)
        @test length(games2) == 4 && occursin("unmapped outcome", only(errors2).second)
    end
end

@testset "phases" begin
    start = startboard()
    @test D.majors_minors(start) == 14 && !D.backrank_sparse(start)
    @test D.phase_starts([start]) == (nothing, nothing)
    @test D.phase_starts(fill(start, 32)) == (31, nothing)            # 30-ply cap
    rook_end = fromfen("4k3/pp3ppp/8/8/8/8/PP3PPP/R3K2R w - - 0 30")
    @test D.majors_minors(rook_end) == 2 && D.phase_starts([rook_end]) == (1, 1)
    @test D.phase_at(1, 1, 1) == "endgame"
    for name in keys(GAMES)
        ph = D.move_phases(D.replay_uci(uci_of(name)).boards)
        rank = Dict("opening" => 1, "middlegame" => 2, "endgame" => 3)
        @test issorted([rank[p] for p in ph])                        # phases never go back
    end
    @test all(==("opening"), D.move_phases(D.replay_uci(uci_of(:fools_mate)).boards))
end

@testset "openings" begin
    book = D.load_openings()
    expected = Dict(:opera => ("C41", "Philidor Defense"), :fools_mate => ("A00", "Barnes Opening: Fool's Mate"),
                    :loyd_stalemate => ("A00", "Van't Kruijs Opening"), :en_passant_castle => ("B02", "Alekhine Defense"),
                    :promotions => ("A00", "Ware Opening"))
    for (name, (eco, oname)) in expected
        o = D.classify_opening(book, D.epd.(D.replay_uci(uci_of(name)).boards))
        @test (o.eco, o.name) == (eco, oname)
    end
    @test D.classify_opening(book, [D.epd(startboard())]) === D.UNKNOWN_OPENING
end
