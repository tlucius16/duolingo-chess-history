"""
Analysis of exported Duolingo Chess games: replays the raw UCI move history,
evaluates every position with Stockfish (reproducibly, with an on-disk cache)
and writes tidy tables and plots. Entry point: `run_analysis(Options(...))`,
or `scripts/analyze.jl` from the command line.
"""
module DuoChessAnalysis

using Chess
using DataFrames
using Dates
using Printf
import Arrow
import CSV
import JSON3
import Plots

export Options, run_analysis

include("config.jl")
include("moves.jl")
include("rawdata.jl")
include("phases.jl")
include("openings.jl")
include("engine.jl")
include("evalcache.jl")
include("labels.jl")
include("accuracy.jl")
include("metrics.jl")
include("bots.jl")
include("plots.jl")
include("pipeline.jl")

end
