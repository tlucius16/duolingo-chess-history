# Per-move and per-game metrics, and the summary tables.
#
# Conventions (as on lichess):
# * Evals are capped to +-1000 cp; a mate score becomes +-1000 after capping.
# * Centipawn loss of a move = max(0, eval before - eval after), mover's POV.
# * Winning chances wc(cp) = 2 / (1 + exp(-0.00368208 * cp)) - 1, in [-1, 1].
#   Expected points = (1 + wc) / 2, in [0, 1]. What a move loses of them gives
#   its rating and label: see labels.jl.
# * ACPL is the mean centipawn loss over all of a side's moves, book moves included.
# * Accuracy of a game, 0 to 100: see accuracy.jl.

const CP_CEILING = 1000
const MATE_CP = 100_000
const WC_K = 0.00368208

"Score as centipawns for the side to move; mate in n -> +-(MATE_CP - n)."
stm_cp(s::Score) = s.kind === :cp ? s.value : (s.value > 0 ? MATE_CP - s.value : -MATE_CP - s.value)
white_cp(s::Score, stm::PieceColor) = stm == WHITE ? stm_cp(s) : -stm_cp(s)
capped(cp::Real) = clamp(cp, -CP_CEILING, CP_CEILING)
winning_chances(cp::Real) = 2 / (1 + exp(-WC_K * capped(cp))) - 1

"Score of a finished position (checkmate/stalemate) without asking the engine."
function terminal_score(b::Board)
    ischeckmate(b) && return Score(:mate, 0)
    isstalemate(b) && return Score(:cp, 0)
    return nothing
end

function player_result(result::AbstractString, color::AbstractString)
    result == DRAW && return "draw"
    return (result == "1-0") == (color == "white") ? "win" : "loss"
end
score_of(r::AbstractString) = r == "win" ? 1.0 : r == "draw" ? 0.5 : 0.0

mean_or_missing(xs) = (v = collect(skipmissing(xs)); isempty(v) ? missing : sum(v) / length(v))
round_accuracy(x) = x === missing ? missing : round(x; digits=1)
per100(count, n) = n == 0 ? missing : 100 * count / n

"""
    game_tables(game, epds, lookup, two_moves, book, rules) -> (move_rows, game_row)

`lookup(epd)` returns the engine's `CachedEval` for a non-terminal position,
`two_moves(epd)` its `TwoMoves`, or `nothing` where they were not searched.
"""
function game_tables(g::GameRecord, epds::Vector{String}, lookup, two_moves, book::OpeningBook, rules::LabelRules)
    boards = g.replay.boards
    nb = length(boards)
    white_evals = Vector{Int}(undef, nb)
    bests = Vector{Union{String,Missing}}(missing, nb)
    mates = Vector{Union{Int,Missing}}(missing, nb)
    for i in 1:nb
        b = boards[i]
        term = terminal_score(b)
        if term === nothing
            ev = lookup(epds[i])
            s = ev.score
            bests[i] = ev.bestmove
            s.kind === :mate && (mates[i] = sidetomove(b) == WHITE ? s.value : -s.value)
        else
            s = term
        end
        white_evals[i] = white_cp(s, sidetomove(b))
    end

    phases = move_phases(boards)
    known = book_plies(book, epds)
    ismate(cp) = cp > MATE_CP ÷ 2
    rows = NamedTuple[]
    previous_rating = ""
    for k in 1:nb-1
        mover = sidetomove(boards[k])
        sign = mover == WHITE ? 1 : -1
        before = sign * capped(white_evals[k])
        after = sign * capped(white_evals[k+1])
        two = two_moves(epds[k])
        facts = MoveFacts(
            board = boards[k], move = g.replay.moves[k],
            before = sign * white_evals[k], after = sign * white_evals[k+1],
            mate_in = sign * mates[k], keeps_mate = ismate(sign * white_evals[k+1]),
            is_first_choice = isequal(bests[k], g.replay.uci[k]), in_book = k <= known,
            two = two, answers = two_moves(epds[k+1]),
            previous = k == 1 ? nothing : g.replay.moves[k-1],
            previous_captured = k > 1 && is_capture(boards[k-1], g.replay.moves[k-1]),
            previous_rating = previous_rating,
            points_before_it = k == 1 ? 0.5 : expected_points(sign * white_evals[k-1]),
        )
        previous_rating = rating(facts, rules)
        push!(rows, (
            match_id = g.match_id,
            ply = k,
            move_number = (k + 1) ÷ 2,
            mover = colorname(mover),
            is_player = colorname(mover) == g.player_color,
            uci = g.replay.uci[k],
            san = g.replay.san[k],
            phase = phases[k],
            eval_before_cp = capped(white_evals[k]),
            eval_after_cp = capped(white_evals[k+1]),
            mate_before = mates[k],
            cpl = max(0, before - after),
            points_lost = round(points_lost(facts); digits=4),
            rating = previous_rating,
            label = move_label(facts, rules),
            best_move = bests[k],
            is_best = bests[k] === missing ? missing : bests[k] == g.replay.uci[k],
            second_gap = two === nothing ? missing : round(gap(two); digits=4),
            epd_before = epds[k],
        ))
    end

    opening = classify_opening(book, epds)
    pres = player_result(g.result, g.player_color)
    side(is_player) = filter(r -> r.is_player == is_player, rows)
    mine, theirs = side(true), side(false)
    acpl(rs) = isempty(rs) ? missing : sum(r.cpl for r in rs) / length(rs)
    me = g.player_color == "white" ? WHITE : BLACK
    accuracy = Dict(zip((WHITE, BLACK), round_accuracy.(game_accuracy(white_evals))))
    phase_accuracies(name, side) = (; (Symbol(name, "_accuracy_", phase) =>
        round_accuracy(phase_accuracy(white_evals, phases, phase, side)) for phase in PHASES)...)
    label_counts(side, rs) = (; (Symbol(side, "_", id) => count(r -> r.label == id, rs) for id in rules.ids)...)
    final = boards[end]
    game_row = (
        match_id = g.match_id,
        timestamp = g.timestamp,
        date = g.timestamp === missing ? missing : Date(g.timestamp),
        player_color = g.player_color,
        opponent = g.opponent,
        opponent_type = g.opponent_type,
        # Only a bot's model id: a person's account id stays out of the tables.
        opponent_bot = isequal(g.opponent_type, "bot") ? g.opponent_id : missing,
        outcome = g.outcome,
        result = g.result,
        player_result = pres,
        player_score = score_of(pres),
        plies = nb - 1,
        final_position = ischeckmate(final) ? "checkmate" : isstalemate(final) ? "stalemate" : "not over",
        end_condition = g.end_condition,
        eco = opening.eco,
        opening = opening.name,
        opening_family = opening.family,
        player_moves = length(mine),
        player_acpl = acpl(mine),
        opponent_acpl = acpl(theirs),
        player_acpl_opening = acpl(filter(r -> r.phase == "opening", mine)),
        player_acpl_middlegame = acpl(filter(r -> r.phase == "middlegame", mine)),
        player_acpl_endgame = acpl(filter(r -> r.phase == "endgame", mine)),
        player_accuracy = accuracy[me],
        opponent_accuracy = accuracy[coloropp(me)],
        phase_accuracies("player", me)...,
        phase_accuracies("opponent", coloropp(me))...,
        label_counts("player", mine)...,
        label_counts("opponent", theirs)...,
    )
    return rows, game_row
end

# ---------------------------------------------------------------------------
# Summaries
# ---------------------------------------------------------------------------

function _side_stats(sub, ids)
    n = nrow(sub)
    return (
        moves = n,
        acpl = n == 0 ? missing : sum(sub.cpl) / n,
        (Symbol(id, "_per100") => per100(count(==(id), sub.label), n) for id in ids)...,
    )
end

"ACPL and the rate of every label per side and phase, pooled over all moves."
function summary_by_phase(moves::DataFrame, ids)
    rows = NamedTuple[]
    for (side, is_player) in (("player", true), ("opponent", false)), phase in (PHASES..., "all")
        sub = moves[(moves.is_player .== is_player) .& ((phase == "all") .| (moves.phase .== phase)), :]
        push!(rows, (side = side, phase = phase, _side_stats(sub, ids)...))
    end
    return DataFrame(rows)
end

function _results(sub)
    n = nrow(sub)
    return (
        games = n,
        wins = count(==("win"), sub.player_result),
        draws = count(==("draw"), sub.player_result),
        losses = count(==("loss"), sub.player_result),
        score_pct = n == 0 ? missing : 100 * sum(sub.player_score) / n,
        player_acpl_mean = mean_or_missing(sub.player_acpl),
        player_accuracy_mean = mean_or_missing(sub.player_accuracy),
    )
end

function results_by_color(games::DataFrame)
    rows = [(player_color = c, _results(games[games.player_color .== c, :])...) for c in ("white", "black")]
    push!(rows, (player_color = "all", _results(games)...))
    return DataFrame(rows)
end

function results_by(games::DataFrame, cols::Vector{Symbol})
    df = combine(_results, groupby(games, cols))
    return sort!(df, [order(:games; rev=true), order(:score_pct; rev=true), cols...])
end

"""
Results and accuracy over time: by calendar month when games have
timestamps, otherwise by blocks of `block` games in list order.
"""
function trend_table(games::DataFrame, moves::DataFrame, ids; block::Int=20)
    timed = games[.!ismissing.(games.timestamp), :]
    if nrow(timed) > 0
        period = [Dates.format(Date(t), "yyyy-mm") for t in timed.timestamp]
        source = "month"
    else
        timed = games
        period = ["games $(lpad(1 + block * ((s - 1) ÷ block), 4, '0'))-$(lpad(block * (1 + (s - 1) ÷ block), 4, '0'))" for s in games.sequence]
        source = "list order"
    end
    mine = moves[moves.is_player, :]
    rows = NamedTuple[]
    for p in sort(unique(period))
        sub = timed[period .== p, :]
        mv = mine[in.(mine.match_id, Ref(Set(sub.match_id))), :]
        push!(rows, (period = p, grouping = source, _results(sub)...,
                     (Symbol(k in (:moves, :acpl) ? "player_$k" : k) => v for (k, v) in pairs(_side_stats(mv, ids)))...))
    end
    return DataFrame(rows)
end
