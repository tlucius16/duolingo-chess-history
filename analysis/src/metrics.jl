# Per-move and per-game metrics, and the summary tables.
#
# Conventions (as on lichess):
# * Evals are capped to +-1000 cp; a mate score becomes +-1000 after capping.
# * Centipawn loss of a move = max(0, eval before - eval after), mover's POV.
# * Winning chances wc(cp) = 2 / (1 + exp(-0.00368208 * cp)) - 1, in [-1, 1].
#   A move that drops the mover's wc by >= 0.3 is a blunder, >= 0.2 a mistake,
#   >= 0.1 an inaccuracy. (Lichess's separate mate-specific advice is not
#   reproduced; mates enter only through the capped value.)
# * ACPL is the mean centipawn loss over all of a side's moves, book moves included.

const CP_CEILING = 1000
const MATE_CP = 100_000
const WC_K = 0.00368208
const JUDGEMENTS = ((0.3, "blunder"), (0.2, "mistake"), (0.1, "inaccuracy"))

"Score as centipawns for the side to move; mate in n -> +-(MATE_CP - n)."
stm_cp(s::Score) = s.kind === :cp ? s.value : (s.value > 0 ? MATE_CP - s.value : -MATE_CP - s.value)
white_cp(s::Score, stm::PieceColor) = stm == WHITE ? stm_cp(s) : -stm_cp(s)
capped(cp::Real) = clamp(cp, -CP_CEILING, CP_CEILING)
winning_chances(cp::Real) = 2 / (1 + exp(-WC_K * capped(cp))) - 1

function judgement(wc_loss::Real)
    for (threshold, name) in JUDGEMENTS
        wc_loss >= threshold && return name
    end
    return ""
end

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
per100(count, n) = n == 0 ? missing : 100 * count / n

"""
    game_tables(game, epds, lookup, book) -> (move_rows, game_row)

`lookup(epd)` returns the engine's `CachedEval` for a non-terminal position.
"""
function game_tables(g::GameRecord, epds::Vector{String}, lookup, book::OpeningBook)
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
    rows = NamedTuple[]
    for k in 1:nb-1
        mover = sidetomove(boards[k])
        sign = mover == WHITE ? 1 : -1
        before = sign * capped(white_evals[k])
        after = sign * capped(white_evals[k+1])
        wc_loss = max(0.0, winning_chances(before) - winning_chances(after))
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
            wc_loss = round(wc_loss; digits=4),
            judgement = judgement(wc_loss),
            best_move = bests[k],
            is_best = bests[k] === missing ? missing : bests[k] == g.replay.uci[k],
            epd_before = epds[k],
        ))
    end

    opening = classify_opening(book, epds)
    pres = player_result(g.result, g.player_color)
    side(is_player) = filter(r -> r.is_player == is_player, rows)
    mine, theirs = side(true), side(false)
    acpl(rs) = isempty(rs) ? missing : sum(r.cpl for r in rs) / length(rs)
    count_j(rs, j) = count(r -> r.judgement == j, rs)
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
        player_inaccuracies = count_j(mine, "inaccuracy"),
        player_mistakes = count_j(mine, "mistake"),
        player_blunders = count_j(mine, "blunder"),
        opponent_inaccuracies = count_j(theirs, "inaccuracy"),
        opponent_mistakes = count_j(theirs, "mistake"),
        opponent_blunders = count_j(theirs, "blunder"),
    )
    return rows, game_row
end

# ---------------------------------------------------------------------------
# Summaries
# ---------------------------------------------------------------------------

function _side_stats(sub)
    n = nrow(sub)
    return (
        moves = n,
        acpl = n == 0 ? missing : sum(sub.cpl) / n,
        inaccuracies_per100 = per100(count(==("inaccuracy"), sub.judgement), n),
        mistakes_per100 = per100(count(==("mistake"), sub.judgement), n),
        blunders_per100 = per100(count(==("blunder"), sub.judgement), n),
    )
end

"ACPL and error rates per side and phase, pooled over all moves."
function summary_by_phase(moves::DataFrame)
    rows = NamedTuple[]
    for (side, is_player) in (("player", true), ("opponent", false)), phase in (PHASES..., "all")
        sub = moves[(moves.is_player .== is_player) .& ((phase == "all") .| (moves.phase .== phase)), :]
        push!(rows, (side = side, phase = phase, _side_stats(sub)...))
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
function trend_table(games::DataFrame, moves::DataFrame; block::Int=20)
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
        ids = Set(timed.match_id[period .== p])
        sub = timed[in.(timed.match_id, Ref(ids)), :]
        mv = mine[in.(mine.match_id, Ref(ids)), :]
        s = _side_stats(mv)
        push!(rows, (period = p, grouping = source, _results(sub)..., player_moves = s.moves,
                     player_acpl = s.acpl, mistakes_per100 = s.mistakes_per100, blunders_per100 = s.blunders_per100))
    end
    return DataFrame(rows)
end
