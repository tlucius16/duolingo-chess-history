# The cases and the values they should give are those of lichess's own test,
# lila modules/analyse/src/test/AccuracyPercentTest.scala: evaluations after each move,
# from a first position at +0.15.
accuracy(evals...; first=WHITE) = D.game_accuracy([15, evals...], first)
times(n, evals...) = repeat(collect(evals), n)
near((white, black), (w, b), within=5) = abs(white - w) <= within && abs(black - b) <= within

@testset "accuracy of a game" begin
    @test all(ismissing, accuracy())
    @test isequal(accuracy(15), (100.0, missing))             # Black has not moved
    @test accuracy(15, 15) == (100, 100)
    @test near(accuracy(-900, -900), (10, 100))               # White blunders at once
    @test near(accuracy(15, 900), (100, 10))
    @test near(accuracy(-900, 0), (10, 10))
    @test near(accuracy(times(20, 15)...), (100, 100), 1)
    @test near(accuracy(times(20, 15)..., -900), (50, 100))   # one blunder in a perfect game
    @test near(accuracy(times(21, 15)..., 900), (100, 50))
    @test near(accuracy(times(5, -50, 15)...), (76, 76), 8)   # 65 centipawns lost with every move
    @test near(accuracy(times(50, -50, 15)...), (76, 76), 8)
    @test near(accuracy(times(50, -135, 15)...), (54, 54), 8)
    @test near(accuracy(times(50, -435, 15)...), (20, 20), 8)
    @test near(accuracy(900, 900; first=BLACK), (100, 10))    # Black moves first
    @test near(accuracy(15, -900; first=BLACK), (10, 100))
end

@testset "accuracy of a move and of a phase" begin
    @test D.win_percent(0) == 50
    @test D.win_percent(D.MATE_CP) ≈ 97.54 atol = 0.01                                # a mate counts as 10 pawns
    @test D.move_accuracy(50, 50) == 100 && D.move_accuracy(50, 60) == 100
    @test D.move_accuracy(60, 50) ≈ 64.58 atol = 0.01
    @test D.move_accuracy(100, 0) == 0
    @test D.population_std([1, 3]) == 1 && D.harmonic_mean([0, 1]) == 1 && D.weighted_mean([10, 20], [3, 1]) == 12.5

    evals, phases = [15, 15, 15, 900, 900, 900], ["opening", "opening", "middlegame", "middlegame", "endgame"]
    @test D.phase_accuracy(evals, phases, "opening", WHITE) == 100
    @test D.phase_accuracy(evals, phases, "middlegame", BLACK) == 100                 # it was White whose move gained it
    @test D.phase_accuracy([15, 15, 900, 900], ["opening", "middlegame", "middlegame"], "middlegame", BLACK) < 20
    @test ismissing(D.phase_accuracy(evals[1:3], phases[1:2], "endgame", WHITE))
    @test ismissing(D.phase_accuracy(evals, phases, "endgame", BLACK))                # only White moved there
end
