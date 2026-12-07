# Command-line entry point for the analysis.
#
#   julia --project=analysis analysis/scripts/analyze.jl [options]
#
#   --data-dir DIR      exported data (default: <repo>/data)
#   --out-dir DIR       tables and plots (default: <data-dir>/analysis)
#   --cache-dir DIR     engine eval cache (default: <data-dir>/cache)
#   --stockfish PATH    engine executable (default: $STOCKFISH_PATH, also read from <repo>/.env,
#                       else `stockfish` on PATH)
#   --nodes N           fixed node budget per position (default: 100000)
#   --depth N           fixed depth instead of nodes
#   --engines N         parallel engine processes, each single-threaded (default: min(4, CPUs-1))
#   --hash MB           hash per engine (default: 16)
#   --no-plots          tables only
#   --allow-errors      skip matches that do not fit the schema instead of stopping

using DuoChessAnalysis

function parse_args(args)
    kw = Dict{Symbol,Any}()
    i = 1
    value() = (i < length(args) || error("missing value after $(args[i])"); args[i+1])
    while i <= length(args)
        a = args[i]
        if a in ("-h", "--help")
            for line in eachline(@__FILE__)
                startswith(line, "#") || break
                println(lstrip(line[2:end]))
            end
            exit(0)
        elseif a == "--data-dir";  kw[:data_dir] = value(); i += 1
        elseif a == "--out-dir";   kw[:out_dir] = value(); i += 1
        elseif a == "--cache-dir"; kw[:cache_dir] = value(); i += 1
        elseif a == "--stockfish"; kw[:engine] = value(); i += 1
        elseif a == "--nodes";     kw[:nodes] = parse(Int, value()); kw[:depth] = nothing; i += 1
        elseif a == "--depth";     kw[:depth] = parse(Int, value()); kw[:nodes] = nothing; i += 1
        elseif a == "--engines";   kw[:engines] = parse(Int, value()); i += 1
        elseif a == "--hash";      kw[:hash_mb] = parse(Int, value()); i += 1
        elseif a == "--no-plots";  kw[:plots] = false
        elseif a == "--allow-errors"; kw[:allow_errors] = true
        else
            error("unknown option $a (see --help)")
        end
        i += 1
    end
    return Options(; kw...)
end

function main()
    DuoChessAnalysis.load_dotenv(joinpath(DuoChessAnalysis.REPO_ROOT, ".env"), ("STOCKFISH_PATH",))
    opts = parse_args(ARGS)
    try
        run_analysis(opts)
    catch err
        if err isa DuoChessAnalysis.DataError || err isa DuoChessAnalysis.OutcomeError
            showerror(stderr, err)
            println(stderr, "\nSTOP: the raw data does not fit the schema assumptions. Run `python exporter/cli.py survey`.")
            exit(3)
        elseif err isa Base.IOError && occursin("spawn", sprint(showerror, err))
            println(stderr, "Could not start the engine $(repr(opts.engine)): set STOCKFISH_PATH or pass --stockfish.")
            exit(1)
        end
        rethrow()
    end
end

main()
