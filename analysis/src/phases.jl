# Game phases, after lichess's "Divider" (majors+minors count and back-rank
# development), without its "mixedness" term; a ply cap stands in for it.
#
#   middlegame starts at the first position where majors+minors <= 10, or
#     either side has fewer than 4 of its own pieces on its back rank, or
#     30 plies (15 moves) have been played;
#   endgame starts at the first position where majors+minors <= 6;
#   a move belongs to the phase of the position it is played from.

const PHASES = ("opening", "middlegame", "endgame")
const OPENING_MAX_PLY = 30

majors_minors(b::Board) = squarecount(occupiedsquares(b)) - squarecount(pieces(b, PAWN)) - 2

backrank_sparse(b::Board) =
    squarecount(pieces(b, WHITE) ∩ SS_RANK_1) < 4 || squarecount(pieces(b, BLACK) ∩ SS_RANK_8) < 4

"""
    phase_starts(boards) -> (middlegame_index, endgame_index)

Indices into `boards` (1 = start position) where each phase begins, or `nothing`.
"""
function phase_starts(boards::AbstractVector{Board})
    mid = findfirst(eachindex(boards)) do i
        b = boards[i]
        majors_minors(b) <= 10 || backrank_sparse(b) || (i - 1) >= OPENING_MAX_PLY
    end
    endgame = findfirst(b -> majors_minors(b) <= 6, boards)
    return mid, endgame
end

function phase_at(i::Integer, mid, endgame)
    endgame !== nothing && i >= endgame && return "endgame"
    mid !== nothing && i >= mid && return "middlegame"
    return "opening"
end

"Phase of each move (move k is played from boards[k])."
function move_phases(boards::AbstractVector{Board})
    mid, endgame = phase_starts(boards)
    return [phase_at(k, mid, endgame) for k in 1:length(boards)-1]
end
