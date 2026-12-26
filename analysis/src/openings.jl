# Naming openings from the lichess chess-openings table (data/openings.tsv,
# CC0-1.0): the deepest position of the game that is a named opening wins,
# so transpositions are recognised.

struct Opening
    eco::String
    name::String
    family::String
    plies::Int
end

const UNKNOWN_OPENING = Opening("?", "Unknown", "Unknown", 0)

struct OpeningBook
    by_epd::Dict{String,Opening}
    max_plies::Int
    positions::Set{String}      # every position on the way to a named opening
end

function load_openings(path::AbstractString=DEFAULT_OPENINGS)
    rows = CSV.File(path; delim='\t', comment="#", types=Dict(:plies => Int), stringtype=String)
    by_epd = Dict{String,Opening}()
    positions = Set{String}()
    seen = Dict{String,Board}("" => startboard())       # lines share their first moves
    for r in rows
        by_epd[r.epd] = Opening(r.eco, r.name, r.family, r.plies)
        line, board = "", seen[""]
        for uci in split(r.uci)
            line *= uci
            board = get!(seen, line) do
                next = domove(board, movefromstring(String(uci)))
                push!(positions, epd(next))
                next
            end
        end
    end
    return OpeningBook(by_epd, maximum(o.plies for o in values(by_epd)), positions)
end

"How many moves from the start stay in the book. `epds[1]` is the start position."
function book_plies(book::OpeningBook, epds::AbstractVector{<:AbstractString})
    left = findfirst(e -> !(e in book.positions), @view epds[2:end])
    return left === nothing ? length(epds) - 1 : left - 1
end

"`epds[i]` is the EPD of boards[i]; returns the deepest named opening reached."
function classify_opening(book::OpeningBook, epds::AbstractVector{<:AbstractString})
    for i in min(length(epds), book.max_plies + 1):-1:2
        o = get(book.by_epd, epds[i], nothing)
        o === nothing || return o
    end
    return UNKNOWN_OPENING
end
