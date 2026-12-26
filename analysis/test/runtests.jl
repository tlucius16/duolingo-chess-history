using Test
using DuoChessAnalysis
using Chess
using DataFrames
using Dates
import JSON3, CSV, Arrow

const D = DuoChessAnalysis
const TESTDATA = joinpath(D.REPO_ROOT, "testdata")
const GAMES = JSON3.read(read(joinpath(TESTDATA, "synthetic_games.json"), String))
const FAKE_ENGINE = `$(Base.julia_cmd()) --startup-file=no --project=$(Base.active_project()) $(joinpath(@__DIR__, "fake_engine.jl"))`
include("fake_engine_score.jl")

uci_of(name) = collect(String, GAMES[name][:uci])
epd4(fen) = join(split(fen)[1:4], " ")

@testset "DuoChessAnalysis" begin
    # all of them, or only the named ones: Pkg.test(test_args=["labels", "engine"])
    for name in (isempty(ARGS) ? ("parsing", "engine", "labels", "accuracy", "pipeline", "bots") : ARGS)
        include("test_$name.jl")
    end
end
