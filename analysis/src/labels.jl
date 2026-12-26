# Move labels: a rating by the expected points a move lost, and special labels
# (forced, book, brilliant, great, miss, tricky). The rules and every threshold are in
# config/move_labels.json, which the practice page and the notebooks read too.

const DEFAULT_LABELS = joinpath(REPO_ROOT, "config", "move_labels.json")

struct LabelRules
    ids::Vector{String}                        # every label, in display order
    limits::Vector{Tuple{Float64,String}}      # expected points lost below the limit -> rating
    special::Any
end

function load_label_rules(path::AbstractString=DEFAULT_LABELS)
    raw = JSON3.read(read(path, String))
    ids = String[l[:id] for l in raw[:labels]]
    limits = [(something(r[:below], Inf), String(r[:id])) for r in raw[:ratings]]
    issorted(first.(limits)) && isinf(last(limits)[1]) || error("$path: ratings must have rising limits, the last one null")
    used = [last.(limits); "best"; String.(collect(keys(raw[:special])))]
    issetequal(used, ids) || error("$path: labels and rules do not match: $(symdiff(used, ids))")
    return LabelRules(ids, limits, raw[:special])
end

"Expected points of the side a score belongs to: 1 is a certain win, 0 a certain loss."
expected_points(cp::Real) = (1 + winning_chances(cp)) / 2
expected_points(s::Score) = expected_points(stm_cp(s))

"One move with everything the rules look at. Scores are from the mover's side."
Base.@kwdef struct MoveFacts
    board::Board                               # before the move
    move::Move
    before::Int                                # centipawns, not capped: mates count as in stm_cp
    after::Int
    mate_in::Union{Int,Missing} = missing      # > 0: the mover can force mate
    keeps_mate::Bool = false                   # still a forced mate (or mate) after the move
    is_first_choice::Bool = false
    in_book::Bool = false
    two::Union{TwoMoves,Nothing} = nothing     # the two best moves here
    answers::Union{TwoMoves,Nothing} = nothing # the opponent's two best answers
    previous::Union{Move,Nothing} = nothing    # the opponent's last move,
    previous_captured::Bool = false
    previous_rating::String = ""               # how good it was,
    points_before_it::Float64 = 0.5            # and the mover's expected points before it
end

points_lost(f::MoveFacts) = max(0.0, expected_points(f.before) - expected_points(f.after))

function rating(f::MoveFacts, rules::LabelRules)
    (f.is_first_choice || f.after >= f.before) && return "best"
    lost = points_lost(f)
    return first(id for (limit, id) in rules.limits if lost < limit)
end

is_capture(b::Board, m::Move) = pieceon(b, to(m)) != EMPTY || moveisep(b, m)
"Pawns' worth of what a move captures."
captured(b::Board, m::Move) = moveisep(b, m) ? 1 : pieceon(b, to(m)) == EMPTY ? 0 : PIECE_POINTS[ptype(pieceon(b, to(m))).val]
const PIECE_POINTS = (1, 3, 3, 5, 10, 0)     # the values that `see` uses

"The most the side to move can win by taking a piece (not a pawn), in pawns."
piece_threat(b::Board) =
    maximum((see(b, m) for m in moves(b) if captured(b, m) >= PIECE_POINTS[KNIGHT.val]); init=0)

"""
The piece a move offers, in pawns: what the opponent can now win by taking a
piece, minus what the move took itself. Zero when there was no choice (out of
check), when the opponent could already take as much, and for a promoted pawn.
"""
function sacrificed(b::Board, m::Move)
    (ischeck(b) || ispromotion(m)) && return 0
    offer = piece_threat(domove(b, m))
    return offer > piece_threat(donullmove(b)) ? max(0, offer - captured(b, m)) : 0
end

gap(t::TwoMoves) = expected_points(t.score) - expected_points(t.second_score)

"""
Moves that nobody has to search for: getting out of check, promoting, taking
back, taking something for free, or simply moving an attacked piece away.
"""
function is_easy(b::Board, m::Move, last_move, last_captured::Bool)
    (ischeck(b) || ispromotion(m)) && return true
    last_captured && last_move !== nothing && to(last_move) == to(m) && return true
    is_capture(b, m) && return see(b, m) > 0
    ischeck(domove(b, m)) && return false
    waiting = donullmove(b)
    return any(to(r) == from(m) && see(waiting, r) > 0 for r in moves(waiting))
end

"Is `t.best` the only good move, and one that has to be found?"
function hard_only_move(b::Board, t::TwoMoves, last_move, last_captured::Bool, rule)
    return gap(t) >= rule[:min_gap] && !is_easy(b, movefromstring(t.best), last_move, last_captured)
end

function is_brilliant(f::MoveFacts, rated, rule)
    (rated in rule[:ratings] && f.two !== nothing) || return false
    without = f.two.best == tostring(f.move) ? f.two.second_score : f.two.score
    return expected_points(f.after) >= rule[:min_points_after] &&
           expected_points(without) <= rule[:max_points_without] &&
           sacrificed(f.board, f.move) >= rule[:min_sacrifice]
end

is_great(f::MoveFacts, rule) =
    f.two !== nothing && f.two.best == tostring(f.move) &&
    hard_only_move(f.board, f.two, f.previous, f.previous_captured, rule)

function is_miss(f::MoveFacts, rated, rule)
    now = expected_points(f.after)
    if isless(0, f.mate_in) && !ismissing(f.mate_in) && f.mate_in <= rule[:mate_in] && !f.keeps_mate
        return now >= rule[:min_points_after_mate]
    end
    # The opponent's error made the position winning; this move only gives that back.
    return rated in rule[:ratings] && f.previous_rating in rule[:ratings] &&
           expected_points(f.before) >= rule[:winning_points] && now >= f.points_before_it
end

function is_tricky(f::MoveFacts, rated, rule)
    (rated in rule[:ratings] && f.answers !== nothing) || return false
    return expected_points(f.answers.second_score) <= rule[:max_points_if_missed] &&
           hard_only_move(domove(f.board, f.move), f.answers, f.move, is_capture(f.board, f.move), rule)
end

"The one label of a move: a special one if it fits, else its rating."
function move_label(f::MoveFacts, rules::LabelRules)
    rated, s = rating(f, rules), rules.special
    length(moves(f.board)) <= s[:forced][:legal_moves] && return "forced"
    f.in_book && rated in s[:book][:ratings] && return "book"
    is_brilliant(f, rated, s[:brilliant]) && return "brilliant"
    is_great(f, s[:great]) && return "great"
    is_miss(f, rated, s[:miss]) && return "miss"
    is_tricky(f, rated, s[:tricky]) && return "tricky"
    return rated
end
