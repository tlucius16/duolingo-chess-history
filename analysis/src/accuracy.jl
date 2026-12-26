# Accuracy, 0 to 100, as lichess computes it.
#
# Source: lila, modules/analyse/src/main/AccuracyPercent.scala, and scalalib's
# Maths.scala for the means. The win percentage is the expected points of
# labels.jl times 100. Two numbers can still differ from lichess's for the same game:
# the search is another one, and lichess rounds.

win_percent(cp::Real) = 100 * expected_points(cp)

"Accuracy of one move from the mover's win percentages before and after it."
function move_accuracy(before::Real, after::Real)
    after >= before && return 100.0
    raw = 103.1668100711649 * exp(-0.04354415386753951 * (before - after)) - 3.166924740191411
    return clamp(raw + 1, 0.0, 100.0)               # + 1: a bonus because the evaluation is not exact
end

harmonic_mean(xs) = length(xs) / sum(1 / max(1, x) for x in xs)
weighted_mean(xs, ws) = sum(xs .* ws) / sum(ws)
population_std(xs) = (m = sum(xs) / length(xs); sqrt(sum((x - m)^2 for x in xs) / length(xs)))

"""
    game_accuracy(evals, first_mover) -> (white, black)

`evals` are White's centipawns of the first position and after every move; the
result is `missing` for a side without a move. A move counts more when the
evaluation swings around it, and the harmonic mean lets single bad moves count.
"""
function game_accuracy(evals::AbstractVector{<:Real}, first_mover::PieceColor=WHITE)
    percents = win_percent.(evals)
    n = length(percents) - 1                        # moves
    accuracies = Dict(WHITE => Float64[], BLACK => Float64[])
    weights = Dict(WHITE => Float64[], BLACK => Float64[])
    window = clamp(n ÷ 10, 2, 8)
    for k in 1:n
        mover = isodd(k) ? first_mover : coloropp(first_mover)
        before, after = mover == WHITE ? (percents[k], percents[k+1]) : (100 - percents[k], 100 - percents[k+1])
        stop = max(k + 1, window)                   # the window ends after the move; the first moves share the first window
        push!(accuracies[mover], move_accuracy(before, after))
        push!(weights[mover], clamp(population_std(@view percents[stop-window+1:stop]), 0.5, 12))
    end
    of(side) = isempty(accuracies[side]) ? missing :
        (weighted_mean(accuracies[side], weights[side]) + harmonic_mean(accuracies[side])) / 2
    return of(WHITE), of(BLACK)
end

"Accuracy of `side` in one phase: that part of the game, from the position it began with."
function phase_accuracy(evals::AbstractVector{<:Real}, phases::AbstractVector{<:AbstractString}, phase, side::PieceColor)
    from, to = findfirst(==(phase), phases), findlast(==(phase), phases)
    from === nothing && return missing
    white, black = game_accuracy(evals[from:to+1], isodd(from) ? WHITE : BLACK)
    return side == WHITE ? white : black
end
