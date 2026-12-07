# Static PNG charts (Plots.jl, GR). Each chart has a CSV twin with the same
# numbers in the output directory, since a PNG has no hover or table view.
#
# Colours follow the reference data-viz palette: your series in blue,
# opponents as gray context (emphasis form); results as a diverging
# blue (win) / neutral gray (draw) / red (loss) encoding.

const INK = "#191919"
const INK_2 = "#666666"
const GRIDLINE = "#e7e7e7"
const AXISLINE = "#c2c2c2"
const YOU = "#257de0"
const CONTEXT = "#c2c2c2"
const RESULT_COLORS = ("#257de0", "#c2c2c2", "#ec4647")   # win, draw, loss
const RESULT_TEXT = ("#ffffff", INK, "#ffffff")

const STYLE = (
    fontfamily = "sans-serif",
    titlefontsize = 11, titlefontcolor = INK, titlelocation = :left,
    guidefontsize = 9, guidefontcolor = INK_2,
    tickfontsize = 8, tickfontcolor = INK_2,
    legendfontsize = 8, legendfontcolor = INK_2,
    foreground_color_axis = AXISLINE, foreground_color_border = AXISLINE,
    gridcolor = GRIDLINE, gridalpha = 1.0, gridlinewidth = 0.5, gridstyle = :solid,
    background_color = :white, foreground_color_legend = nothing,
    size = (900, 480), dpi = 150, margin = 5Plots.mm,
    legend = :outertop, legend_columns = -1,
)

_fmt(x) = x === missing ? "–" : @sprintf("%.0f", x)

function rolling_mean(y::AbstractVector, window::Int)
    out = similar(y, Float64)
    for i in eachindex(y)
        lo = max(firstindex(y), i - window + 1)
        out[i] = sum(@view y[lo:i]) / (i - lo + 1)
    end
    return out
end

function plot_acpl_trend(games::DataFrame, path::AbstractString; window::Int=20)
    g = games[.!ismissing.(games.player_acpl), :]
    nrow(g) == 0 && return nothing
    use_dates = all(!ismissing, g.timestamp)
    sort!(g, use_dates ? :timestamp : :sequence)
    x = use_dates ? collect(g.timestamp) : collect(g.sequence)
    y = Float64.(g.player_acpl)
    w = min(window, length(y))
    roll = rolling_mean(y, w)
    p = Plots.scatter(x, y; STYLE..., markersize = 3.5, markercolor = CONTEXT, markerstrokewidth = 0,
        label = "One game",
        title = "Your average centipawn loss per game (lower is better)",
        ylabel = "ACPL", xlabel = use_dates ? "" : "Game number (match-list order; no timestamps found)",
        ylims = (0, max(10, maximum(y)) * 1.08))
    Plots.plot!(p, x, roll; linewidth = 2, linecolor = YOU, label = "$w-game rolling mean")
    Plots.annotate!(p, x[end], roll[end], Plots.text("  $(_fmt(roll[end]))", INK, :left, 8))
    Plots.savefig(p, path)
    return path
end

"""
Two bars per category: you (blue) and your opponents (gray context).
A missing value draws no bar (it is not a zero); `counts` go under each tick.
"""
function _paired_bars(categories, you, opp, counts_you, counts_opp, title, ylabel, path)
    n = length(categories)
    xs = collect(1:n)
    tofloat(v) = v === missing ? NaN : Float64(v)
    vals_you, vals_opp = tofloat.(you), tofloat.(opp)
    present = filter(!isnan, vcat(vals_you, vals_opp))
    top = max(1.0, isempty(present) ? 1.0 : maximum(present)) * 1.15
    ticks = ["$c
you $a · opp. $b moves" for (c, a, b) in zip(categories, counts_you, counts_opp)]
    p = Plots.bar(xs .- 0.2, vals_you; STYLE..., bar_width = 0.38, fillcolor = YOU, linewidth = 0,
        label = "You", title = title, ylabel = ylabel,
        xticks = (xs, ticks), ylims = (0, top), grid = :y)
    Plots.bar!(p, xs .+ 0.2, vals_opp; bar_width = 0.38, fillcolor = CONTEXT, linewidth = 0, label = "Opponents")
    for (x, v) in zip(xs, vals_you)   # label your bars only (selective direct labels)
        isnan(v) || Plots.annotate!(p, x - 0.2, v + top * 0.02, Plots.text(@sprintf("%.1f", v), INK, :bottom, 8))
    end
    Plots.savefig(p, path)
    return path
end

function plot_acpl_by_phase(phase::DataFrame, path::AbstractString)
    pick(side, col) = [only(phase[(phase.side .== side) .& (phase.phase .== ph), col]) for ph in PHASES]
    _paired_bars(["Opening", "Middlegame", "Endgame"], pick("player", :acpl), pick("opponent", :acpl),
        pick("player", :moves), pick("opponent", :moves),
        "Average centipawn loss by game phase", "ACPL (lower is better)", path)
end

function plot_error_rates(phase::DataFrame, path::AbstractString)
    row(side) = phase[(phase.side .== side) .& (phase.phase .== "all"), :][1, :]
    rates(r) = [r.inaccuracies_per100, r.mistakes_per100, r.blunders_per100]
    me, them = row("player"), row("opponent")
    _paired_bars(["Inaccuracies", "Mistakes", "Blunders"], rates(me), rates(them),
        fill(me.moves, 3), fill(them.moves, 3),
        "Errors per 100 moves (win-chance drop of 10 / 20 / 30 points)", "per 100 moves", path)
end

"100% stacked horizontal bars of win/draw/loss shares, first label on top."
function plot_result_shares(labels, wins, draws, losses, title, path)
    n = length(labels)
    totals = wins .+ draws .+ losses
    shares = [100 .* wins ./ totals, 100 .* draws ./ totals, 100 .* losses ./ totals]
    ys = collect(n:-1:1)
    p = Plots.plot(; STYLE..., title = title, xlims = (0, 100), ylims = (0.4, n + 0.6),
        yticks = (ys, labels), xticks = (0:25:100, ["$(t)%" for t in 0:25:100]), grid = :x,
        size = (900, 150 + 38 * n))
    start = zeros(n)
    for (k, name) in enumerate(("Win", "Draw", "Loss"))
        stop = start .+ shares[k]
        Plots.bar!(p, ys, stop; fillrange = start, orientation = :horizontal, bar_width = 0.62,
            fillcolor = RESULT_COLORS[k], linecolor = :white, linewidth = 1.5, label = name)
        for i in 1:n   # in-segment label only where it fits
            shares[k][i] >= 9 && Plots.annotate!(p, (start[i] + stop[i]) / 2, ys[i],
                Plots.text(@sprintf("%.0f%%", shares[k][i]), RESULT_TEXT[k], :center, 8))
        end
        start = stop
    end
    Plots.savefig(p, path)
    return path
end

function plot_results_by_color(by_color::DataFrame, path::AbstractString)
    rows = by_color[by_color.games .> 0, :]
    nrow(rows) == 0 && return nothing
    names = Dict("white" => "As White", "black" => "As Black", "all" => "All games")
    labels = ["$(names[c]) (n=$n)" for (c, n) in zip(rows.player_color, rows.games)]
    plot_result_shares(labels, rows.wins, rows.draws, rows.losses, "Results by colour", path)
end

function plot_results_by_opening(by_family::DataFrame, path::AbstractString; top::Int=10)
    nrow(by_family) == 0 && return nothing
    df = sort(by_family, [order(:games; rev=true), :opening_family])
    head = first(df, top)
    labels = ["$(f) (n=$n)" for (f, n) in zip(head.opening_family, head.games)]
    wins, draws, losses = collect(head.wins), collect(head.draws), collect(head.losses)
    if nrow(df) > top
        rest = df[top+1:end, :]
        push!(labels, "Other $(nrow(rest)) openings (n=$(sum(rest.games)))")
        push!(wins, sum(rest.wins)); push!(draws, sum(rest.draws)); push!(losses, sum(rest.losses))
    end
    plot_result_shares(labels, wins, draws, losses, "Results by opening (most played first)", path)
end

"Folded levels: \"levels 0, 10\", or a count and range when there are many."
function _level_list(levels)
    lv = sort(collect(skipmissing(levels)))
    isempty(lv) && return "other games"
    length(lv) == 1 && return "level $(lv[1])"
    length(lv) <= 3 && return "levels " * join(lv, ", ")
    return "$(length(lv)) other levels, $(first(lv))-$(last(lv))"
end

"""
One bar per bot family and level, families in config order and levels
ascending. Levels with fewer than `min_games` games are folded into one bar
per family.
"""
function plot_results_by_bot_level(by_level::DataFrame, path::AbstractString; min_games::Int=3)
    nrow(by_level) == 0 && return nothing
    labels, wins, draws, losses = String[], Int[], Int[], Int[]
    add!(label, rows) = (push!(labels, "$label (n=$(sum(rows.games)))"); push!(wins, sum(rows.wins));
                         push!(draws, sum(rows.draws)); push!(losses, sum(rows.losses)))
    for family in unique(by_level.bot_family)
        sub = by_level[by_level.bot_family .== family, :]
        for r in eachrow(sub)
            (r.games >= min_games && !ismissing(r.bot_level)) && add!("$family $(r.bot_level)", DataFrame(r))
        end
        small = sub[(sub.games .< min_games) .| ismissing.(sub.bot_level), :]
        nrow(small) > 0 && add!(nrow(small) == nrow(sub) && all(ismissing, sub.bot_level) ? family :
                                "$family: $(_level_list(small.bot_level))", small)
    end
    plot_result_shares(labels, wins, draws, losses,
        "Results by bot level (levels compare only within a family)", path)
end

function write_plots(out_dir::AbstractString, games, phase, by_color, by_family; by_bot_level=nothing)
    ENV["GKSwstype"] = get(ENV, "GKSwstype", "100")   # render off-screen
    dir = mkpath(joinpath(out_dir, "plots"))
    written = filter(!isnothing, [
        plot_acpl_trend(games, joinpath(dir, "acpl_trend.png")),
        plot_acpl_by_phase(phase, joinpath(dir, "acpl_by_phase.png")),
        plot_error_rates(phase, joinpath(dir, "error_rates.png")),
        plot_results_by_color(by_color, joinpath(dir, "results_by_color.png")),
        plot_results_by_opening(by_family, joinpath(dir, "results_by_opening.png")),
        by_bot_level === nothing ? nothing :
            plot_results_by_bot_level(by_bot_level, joinpath(dir, "results_by_bot_level.png")),
    ])
    return written
end
