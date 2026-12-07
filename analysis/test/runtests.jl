using Test
using DuoChessAnalysis
using Chess
using DataFrames
using Dates
import JSON3, CSV, Arrow

const D = DuoChessAnalysis
const TESTDATA = joinpath(D.REPO_ROOT, "testdata")
const GAMES = JSON3.read(read(joinpath(TESTDATA, "synthetic_games.json"), String))

uci_of(name) = collect(String, GAMES[name][:uci])
epd4(fen) = join(split(fen)[1:4], " ")

@testset "DuoChessAnalysis" begin
    include("test_parsing.jl")
end
