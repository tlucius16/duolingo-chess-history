const RULES = D.load_label_rules()

"A quiet first move, with only the facts a test cares about changed."
facts(; board=startboard(), move="e2e4", before=0, after=0, kw...) =
    D.MoveFacts(; board, move=movefromstring(move), before, after, kw...)
label(; kw...) = D.move_label(facts(; kw...), RULES)
two(best, cp, second, second_cp) = D.TwoMoves(best, D.Score(:cp, cp), second, D.Score(:cp, second_cp))

@testset "expected points and ratings" begin
    @test D.expected_points(0) == 0.5
    @test D.expected_points(300) + D.expected_points(-300) ≈ 1
    @test D.expected_points(D.Score(:mate, 3)) == D.expected_points(1000)
    @test first.(RULES.limits) == [0.02, 0.05, 0.10, 0.20, Inf]                   # Chess.com's published limits
    # from an even position: 1 - 2 * points lost = winning chances after the move
    after(points) = round(Int, -log(2 / (1 - 2points) - 1) / D.WC_K)
    for (points, id) in ((0.01, "excellent"), (0.03, "good"), (0.07, "inaccuracy"), (0.15, "mistake"), (0.25, "blunder"))
        @test D.points_lost(facts(after=after(points))) ≈ points atol = 1e-3
        @test label(after=after(points)) == id
    end
    @test label(after=10) == "best" && label(after=-1) == "excellent"
    @test label(after=-1, is_first_choice=true) == "best"
end

@testset "book" begin
    book = D.load_openings()
    epds = D.epd.(D.replay_uci(uci_of(:opera)).boards)
    known = D.book_plies(book, epds)
    @test 4 <= known < length(epds) - 1                                           # Philidor, then on their own
    @test all(e in book.positions for e in epds[2:known+1]) && !(epds[known+2] in book.positions)
    @test D.book_plies(book, epds[1:1]) == 0
    @test D.book_plies(book, epds[1:3]) == 2                                      # the whole game is book
    @test label(in_book=true, after=-60) == "book"
    @test label(in_book=true, after=-400) == "blunder"                            # known, but still losing
end

@testset "forced moves" begin
    corner = fromfen("7k/8/8/8/8/8/r7/7K w - - 0 1")                              # the rook covers the second rank: Kg1
    @test [tostring(m) for m in moves(corner)] == ["h1g1"]
    @test label(board=corner, move="h1g1", before=-900, after=-900) == "forced"
    @test label(board=corner, move="h1g1", before=0, after=-900) == "forced"      # whatever the engine thinks of it
    @test label(board=corner, move="h1g1", in_book=true) == "forced"
    choice = fromfen("1kR2Q2/1p2n3/8/8/8/8/8/6K1 b - - 0 1")                      # check, but ...Nxc8 and ...Ka7 are possible
    @test issetequal(tostring.(moves(choice)), ["e7c8", "b8a7"])
    @test label(board=choice, move="b8a7", before=-68, after=-1000) == "blunder"
end

@testset "sacrifices and brilliant moves" begin
    g = D.replay_uci(uci_of(:opera))
    k = findfirst(==("b3b8"), g.uci)                                              # 16.Qb8+!! Nxb8 17.Rd8#
    queen, move = g.boards[k], "b3b8"
    @test D.sacrificed(queen, g.moves[k]) == 10
    @test D.sacrificed(startboard(), movefromstring("e2e4")) == 0
    trade = fromfen("4k3/8/2p5/3p4/8/2N5/8/3RK3 w - - 0 1")
    @test D.sacrificed(trade, movefromstring("c3d5")) == 1                        # a knight for two pawns
    @test D.sacrificed(trade, movefromstring("c3b5")) == 3                        # a knight for nothing
    hanging = fromfen("4k3/8/8/1p6/2N5/8/8/4K3 w - - 0 1")
    @test D.sacrificed(hanging, movefromstring("e1e2")) == 0                      # it was already lost
    @test D.sacrificed(startboard(), movefromstring("a2a3")) == 0
    promotes = fromfen("8/5P2/3bk3/8/8/8/8/5RK1 w - - 0 1")
    @test D.sacrificed(promotes, movefromstring("f7f8q")) == 0                    # ...Bxf8 wins a pawn, not a queen
    in_check = fromfen("4k3/8/8/8/8/8/4r3/R3K2b w - - 0 1")
    @test D.sacrificed(in_check, movefromstring("e1f1")) == 0                     # no choice, no sacrifice
    sound = (board=queen, move=move, before=600, after=600, is_first_choice=true)
    @test label(; sound..., two=two(move, 600, "b3b7", 300)) == "brilliant"
    @test label(; sound..., two=two(move, 990, "b3b7", 950)) != "brilliant"       # winning anyway
    @test label(; sound..., before=-300, after=-300, two=two(move, -300, "b3b7", -400)) != "brilliant"   # still lost
    @test label(; sound...) == "best"                                             # not searched for two moves
end

@testset "great moves" begin
    quiet = (move="g1f3", is_first_choice=true)
    @test label(; quiet..., two=two("g1f3", 0, "b1c3", -400)) == "great"
    @test label(; quiet..., two=two("g1f3", 0, "b1c3", -20)) == "best"            # the second move is fine too
    @test label(move="b1c3", after=-400, two=two("g1f3", 0, "b1c3", -400)) == "blunder"
    board = fromfen("4k3/8/8/3r4/8/2N5/8/4K3 w - - 0 1")
    rook = (board=board, move="c3d5", is_first_choice=true, two=two("c3d5", 0, "e1e2", -400))
    @test label(; rook...) == "best"                                              # just takes a free rook
    even = fromfen("4k3/8/4p3/3n4/8/2N5/8/4K3 w - - 0 1")
    retake = (board=even, move="c3d5", is_first_choice=true, two=two("c3d5", 0, "e1e2", -400), previous=movefromstring("f6d5"))
    @test label(; retake...) == "great"
    @test label(; retake..., previous_captured=true) == "best"                    # only takes back
end

@testset "easy moves" begin
    easy(fen, move; last=nothing, captured=false) =
        D.is_easy(fromfen(fen), movefromstring(move), last === nothing ? nothing : movefromstring(last), captured)
    @test easy("4k3/8/8/8/8/8/4r3/4K3 w - - 0 1", "e1e2")                         # out of check
    @test easy("8/5P2/8/2k5/8/8/8/6K1 w - - 0 1", "f7f8q")                        # promotes
    @test easy("4k3/8/2p5/1p6/B7/8/8/4K3 w - - 0 1", "a4b3")                      # moves an attacked bishop away
    @test !easy("4k3/8/2p5/1p6/B7/8/8/4K3 w - - 0 1", "e1e2")
    @test !easy("4k3/8/2p5/8/B7/8/8/4K3 w - - 0 1", "a4b3")                       # nothing attacks it
    @test easy("r3k3/8/8/1p6/N7/8/8/4K3 w - - 0 1", "a4c5")                     # attacked, a quiet way out
    @test !easy("r3k3/8/8/3N4/2p1p3/1p6/8/4K3 w - - 0 1", "d5c7")                 # a fork with check
end

@testset "misses" begin
    after_error = (before=400, previous_rating="blunder", points_before_it=0.5)
    @test label(; after_error..., after=20) == "miss"                             # the gift is gone, nothing worse
    @test label(; after_error..., after=-300) == "blunder"                        # worse than before the gift
    @test label(; after_error..., after=20, previous_rating="good") == "blunder"
    @test label(; after_error..., after=390) == "excellent"
    mate = (before=D.MATE_CP - 1, mate_in=1)
    @test label(; mate..., after=D.MATE_CP - 3, keeps_mate=true) != "miss"        # a slower mate
    @test label(; mate..., after=900) == "miss"
    @test label(before=D.MATE_CP - 3, mate_in=3, after=990) == "excellent"        # still winning: a longer mate costs nothing
    @test label(; mate..., after=-500) == "blunder"
    @test label(before=-D.MATE_CP + 2, mate_in=-1, after=-D.MATE_CP + 1) != "miss" # being mated is no chance
end

@testset "tricky moves" begin
    imperfect = (move="e2e4", after=-30)                                          # "good"
    @test label(; imperfect...) == "good"
    @test label(; imperfect..., answers=two("d7d5", 30, "a7a6", -400)) == "tricky"
    @test label(; imperfect..., answers=two("d7d5", 30, "a7a6", 20)) == "good"            # many good answers
    takes = fromfen("4k3/8/8/8/3n4/8/4P3/4K3 w - - 0 1")
    @test label(board=takes, move="e2e3", after=-30, answers=two("d4c6", 30, "e8e7", -400)) == "good"   # an easy answer
    @test label(; imperfect..., after=-600, answers=two("d7d5", 600, "a7a6", -400)) == "blunder"
end

@testset "broken rule files are refused" begin
    good = read(D.DEFAULT_LABELS, String)
    mktempdir() do dir
        path = joinpath(dir, "labels.json")
        for bad in ("\"below\": 0.02" => "\"below\": 0.07", "\"id\": \"tricky\"" => "\"id\": \"trap\"")
            write(path, replace(good, bad))
            @test_throws ErrorException D.load_label_rules(path)
        end
    end
end
