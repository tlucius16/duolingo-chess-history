# The fake engine's rules, shared with the tests that check its output.
using Chess: fromfen, moves, tostring

const FAKE_GAP = 500      # how much worse its second move is
fake_cp(fen::AbstractString) = mod(sum(Int, codeunits(fen)), 401) - 200
"Its two best moves: the first legal ones by name."
fake_moves(fen::AbstractString) = first(sort!(tostring.(moves(fromfen(String(fen))))), 2)
