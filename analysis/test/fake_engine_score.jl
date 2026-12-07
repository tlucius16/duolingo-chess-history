# The fake engine's scoring rule, shared with the tests that check its output.
fake_cp(fen::AbstractString) = mod(sum(Int, codeunits(fen)), 401) - 200
