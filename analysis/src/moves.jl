# Replaying Duolingo's UCI moveHistory with Chess.jl.

const UCI_RE = r"^[a-h][1-8][a-h][1-8][qrbn]?$"

struct MoveError <: Exception
    ply::Int
    uci::Any
    reason::String
    fen::String
end
Base.showerror(io::IO, e::MoveError) =
    print(io, "MoveError: ply $(e.ply) ($(repr(e.uci))): $(e.reason) in position $(e.fen)")

"""
Positions of a game: `boards[1]` is the start, `boards[i+1]` follows `moves[i]`.
"""
struct Replay
    boards::Vector{Board}
    moves::Vector{Move}
    uci::Vector{String}
    san::Vector{String}
end

"""
    replay_uci(moves) -> Replay

Plays standard UCI moves from the initial position. Anything that is not a
legal move (including Chess960-style `e1h1` castling) throws a `MoveError`,
matching the Python exporter's strictness.
"""
function replay_uci(ucis)
    board = startboard()
    boards, ms, us, sans = Board[board], Move[], String[], String[]
    for (ply, u) in enumerate(ucis)
        (u isa AbstractString && occursin(UCI_RE, u)) ||
            throw(MoveError(ply, u, "not a UCI move string", fen(board)))
        m = movefromstring(String(u))
        (m !== nothing && m in moves(board)) ||
            throw(MoveError(ply, u, "illegal move", fen(board)))
        push!(sans, movetosan(board, m))
        push!(ms, m)
        push!(us, String(u))
        board = domove(board, m)
        push!(boards, board)
    end
    return Replay(boards, ms, us, sans)
end

"""
    epd(board) -> "placement side castling ep"

En passant square only when an en passant capture is actually legal, the
same convention as python-chess's `Board.epd()`, so EPDs from both sides
(eval cache keys, the opening table) agree.
"""
function epd(b::Board)
    fields = split(fen(b))
    ep = any(m -> moveisep(b, m), moves(b)) ? tostring(epsquare(b)) : "-"
    return string(fields[1], ' ', fields[2], ' ', fields[3], ' ', ep)
end

"Only result possible when the final position is checkmate or stalemate (else `nothing`)."
function result_implied_by_board(b::Board)
    ischeckmate(b) && return sidetomove(b) == WHITE ? "0-1" : "1-0"
    isstalemate(b) && return DRAW
    return nothing
end

colorname(c::PieceColor) = c == WHITE ? "white" : "black"
