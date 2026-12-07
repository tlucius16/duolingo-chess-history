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
end

function load_openings(path::AbstractString=DEFAULT_OPENINGS)
    rows = CSV.File(path; delim='\t', comment="#", types=Dict(:plies => Int), stringtype=String)
    by_epd = Dict{String,Opening}()
    for r in rows
        by_epd[r.epd] = Opening(r.eco, r.name, r.family, r.plies)
    end
    return OpeningBook(by_epd, maximum(o.plies for o in values(by_epd)))
end

"`epds[i]` is the EPD of boards[i]; returns the deepest named opening reached."
function classify_opening(book::OpeningBook, epds::AbstractVector{<:AbstractString})
    for i in min(length(epds), book.max_plies + 1):-1:2
        o = get(book.by_epd, epds[i], nothing)
        o === nothing || return o
    end
    return UNKNOWN_OPENING
end
