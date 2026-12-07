@testset "UCI info parsing" begin
    @test D.parse_info_score("info depth 20 seldepth 30 multipv 1 score cp 34 nodes 100 pv e2e4") == D.Score(:cp, 34)
    @test D.parse_info_score("info depth 20 score mate -3 nodes 100") == D.Score(:mate, -3)
    @test D.parse_info_score("info depth 20 score cp 34 lowerbound nodes 100") === nothing
    @test D.parse_info_score("info depth 20 score cp 34 upperbound") === nothing
    @test D.parse_info_score("info depth 20 multipv 2 score cp 10") === nothing
    @test D.parse_info_score("info string NNUE evaluation using nn.nnue") === nothing
    @test D.parse_info_score("info depth 5 currmove e2e4 currmovenumber 1") === nothing
    @test D.parse_info_score("info score cp") === nothing
    @test_throws ErrorException D.SearchLimit()
    @test_throws ErrorException D.SearchLimit(nodes=1, depth=1)
    @test D.go_command(D.SearchLimit(nodes=5000)) == "go nodes 5000"
    @test D.go_command(D.SearchLimit(depth=12)) == "go depth 12"
end

@testset "eval cache" begin
    mktempdir() do dir
        lim = D.SearchLimit(nodes=1000)
        c = D.open_cache(dir, "Fish 1", lim, 16)
        D.store!(c, "8/8/8/8/8/8/8/K1k5 w - -", D.Score(:cp, 0), "a1a2")
        D.store!(c, "epd two", D.Score(:mate, -2), "(none)")
        close(c)
        open(c.path, "a") do io; print(io, "truncated\tcp\t1"); end      # crash mid-line
        c2 = D.open_cache(dir, "Fish 1", lim, 16)
        @test length(c2) == 2 && c2.skipped_lines == 1
        @test c2["epd two"] == D.CachedEval(D.Score(:mate, -2), "(none)")
        D.store!(c2, "epd three", D.Score(:cp, 7), "e2e4")
        close(c2)
        c3 = D.open_cache(dir, "Fish 1", lim, 16)
        @test length(c3) == 3 && c3.skipped_lines == 1                    # new row not glued on
        close(c3)
        @test D.cache_path(dir, "Fish 2", lim, 16) != c.path               # other engine, other file
        @test D.cache_path(dir, "Fish 1", D.SearchLimit(nodes=2000), 16) != c.path
        write(c.path, "# something else\n")
        @test_throws ErrorException D.open_cache(dir, "Fish 1", lim, 16)
    end
end

@testset "UCI driver against a fake engine" begin
    e = D.start_engine(FAKE_ENGINE)
    try
        @test e.id == "FakeFish 1.0"
        epd = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq -"
        score, best = D.analyse(e, epd, D.SearchLimit(nodes=1000))
        @test score == D.Score(:cp, fake_cp(epd * " 0 1"))   # lowerbound and multipv 2 lines ignored
        @test best == "e2e4"
        @test D.analyse(e, "MATEIN2", D.SearchLimit(depth=3))[1] == D.Score(:mate, -2)
    finally
        D.stop_engine(e)
    end
    @test process_exited(e.proc)
end

stockfish = get(ENV, "STOCKFISH_PATH", "")
if !isempty(stockfish) && isfile(stockfish)
    @testset "real Stockfish: determinism at fixed nodes" begin
        lim = D.SearchLimit(nodes=20_000)
        pos = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq -"   # Qxf7# available
        mid = "r1bq1rk1/ppp2ppp/2np1n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - -"
        e1, e2 = D.start_engine(stockfish), D.start_engine(stockfish)
        try
            @test startswith(e1.id, "Stockfish")
            @test D.analyse(e1, pos, lim) == (D.Score(:mate, 1), "h5f7")
            a = D.analyse(e1, mid, lim)
            D.analyse(e1, pos, lim)                       # different history in between
            @test D.analyse(e1, mid, lim) == a            # same engine, same answer
            @test D.analyse(e2, mid, lim) == a            # other process, same answer
        finally
            D.stop_engine(e1); D.stop_engine(e2)
        end
    end
else
    @info "STOCKFISH_PATH not set: skipping the real-engine test"
end
