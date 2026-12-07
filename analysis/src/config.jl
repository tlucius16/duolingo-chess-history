# Shared mapping config (config/duolingo.json) and the field-level rules that
# must behave exactly like the Python exporter's (outcome mapping, timestamps).

const REPO_ROOT = normpath(joinpath(@__DIR__, "..", ".."))
const DEFAULT_MAPPING = joinpath(REPO_ROOT, "config", "duolingo.json")
const DEFAULT_OPENINGS = joinpath(@__DIR__, "..", "data", "openings.tsv")
const VALID_RESULTS = ("1-0", "0-1", "1/2-1/2")
const DRAW = "1/2-1/2"

"Marker for a JSON key that is absent (distinct from JSON null, which reads as `nothing`)."
struct MissingField end
const MISSING_FIELD = MissingField()

"A bot family and the pattern that reads its level from the bot's model id."
struct BotRule
    family::String
    pattern::Regex
end

struct Mapping
    outcome_map::Dict{String,String}
    outcome_verified::Bool
    player_colors::Vector{String}
    in_progress_statuses::Vector{String}
    timestamp_fields::Vector{String}
    bot_levels::Vector{BotRule}
end

function _bot_rule(path, r)
    family, pattern = String(r[:family]), String(r[:pattern])
    occursin("(?<level>", pattern) || error("$path: bot_levels pattern for $(repr(family)) has no (?<level>...) group")
    return BotRule(family, Regex(pattern))
end

function load_mapping(path::AbstractString=DEFAULT_MAPPING)
    raw = JSON3.read(read(path, String))
    outcome = raw[:outcome_to_result]
    mapping = Mapping(
        Dict(String(k) => String(v) for (k, v) in pairs(outcome[:map])),
        Bool(outcome[:verified]),
        String.(collect(raw[:player_colors])),
        String.(collect(get(raw, :in_progress_statuses, String[]))),
        String.(collect(get(raw, :timestamp_fields, String[]))),
        BotRule[_bot_rule(path, r) for r in get(raw, :bot_levels, [])],
    )
    bad = filter(p -> !(p.second in VALID_RESULTS), mapping.outcome_map)
    isempty(bad) || error("$path: outcome_to_result.map has invalid PGN results: $bad")
    return mapping
end

"""
    load_dotenv(path, keys; env=ENV) -> names set

Reads `KEY=VALUE` lines from a .env file like the exporter does (variables
already set win, blank values are ignored, quotes are stripped), but only for
the given `keys`: the analysis needs STOCKFISH_PATH, never the Duolingo token.
"""
function load_dotenv(path::AbstractString, keys; env::AbstractDict=ENV)
    isfile(path) || return String[]
    loaded = String[]
    for raw_line in eachline(path)
        line = strip(raw_line)
        (isempty(line) || startswith(line, '#') || !occursin('=', line)) && continue
        key, value = strip.(split(line, '='; limit=2))
        startswith(key, "export ") && (key = strip(key[8:end]))
        (length(value) >= 2 && value[1] == value[end] && value[1] in ('"', '\'')) &&(value = value[2:end-1])
        (key in keys && !isempty(value) && !haskey(env, key)) || continue
        env[String(key)] = String(value)
        push!(loaded, String(key))
    end
    return loaded
end

struct OutcomeError <: Exception
    msg::String
end
Base.showerror(io::IO, e::OutcomeError) = print(io, "OutcomeError: ", e.msg)

"""
    outcome_to_result(outcome, mapping) -> "1-0" | "0-1" | "1/2-1/2"

Unknown or non-string values throw; they never become "*".
"""
function outcome_to_result(outcome, mapping::Mapping)
    outcome === MISSING_FIELD && throw(OutcomeError("match has no 'outcome' field"))
    outcome isa AbstractString ||
        throw(OutcomeError("outcome is $(typeof(outcome)) $(repr(outcome)), expected a string"))
    haskey(mapping.outcome_map, outcome) || throw(OutcomeError(
        "unmapped outcome value $(repr(outcome)) (mapped: $(join(repr.(sort(collect(keys(mapping.outcome_map)))), ", "))); " *
        "add it to config/duolingo.json after checking `survey`"))
    return mapping.outcome_map[outcome]
end

const _PART_RE = r"^([^\[\]]+)((?:\[-?\d+\])*)$"

"""
    get_path(obj, "detail.match.moveTimestamps[0]")

Navigate a dotted path through JSON objects; `[n]` indexes an array from 0 and
`[-1]` from the end, as in the exporter. Absent keys or indexes give
`MISSING_FIELD`; a malformed path throws `ArgumentError`.
"""
function get_path(obj, dotted::AbstractString)
    node = obj
    for part in split(dotted, '.')
        m = match(_PART_RE, part)
        m === nothing && throw(ArgumentError("bad path segment $(repr(part)) in $(repr(dotted))"))
        key = Symbol(m[1])
        (node isa AbstractDict && haskey(node, key)) || return MISSING_FIELD
        node = node[key]
        for idx in eachmatch(r"-?\d+", m[2])
            i = parse(Int, idx.match)
            node isa AbstractVector || return MISSING_FIELD
            n = length(node)
            -n <= i < n || return MISSING_FIELD
            node = node[i < 0 ? n + i + 1 : i + 1]
        end
    end
    return node
end

const _TS_MIN = DateTime(2015, 1, 1)
const _TS_MAX = DateTime(2101, 1, 1)   # exclusive: years 2015-2100, as in the exporter
const _ISO_RE = r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$"
const _NUM_RE = r"^\d+(\.\d+)?$"

_in_range(dt::DateTime) = _TS_MIN <= dt < _TS_MAX

"""
    parse_timestamp(value) -> DateTime (UTC) or nothing

Epoch seconds, milliseconds or microseconds (number or numeric string), or
ISO-8601 (naive means UTC). Same rules as duochess.games.parse_timestamp.
"""
function parse_timestamp(value)
    (value === nothing || value isa Bool || value === MISSING_FIELD) && return nothing
    if value isa AbstractString
        text = strip(value)
        if occursin(_NUM_RE, text)
            value = parse(Float64, text)
        else
            m = match(_ISO_RE, text)
            m === nothing && return nothing
            y, mo, d = parse.(Int, (m[1], m[2], m[3]))
            h = m[4] === nothing ? 0 : parse(Int, m[4])
            mi = m[5] === nothing ? 0 : parse(Int, m[5])
            s = m[6] === nothing ? 0 : parse(Int, m[6])
            ms = m[7] === nothing ? 0 : floor(Int, parse(Float64, m[7]) * 1000)
            dt = try
                DateTime(y, mo, d, h, mi, s, ms)
            catch
                return nothing
            end
            tz = m[8]
            if tz !== nothing && tz != "Z"
                sign = tz[1] == '-' ? -1 : 1
                digits = replace(tz[2:end], ":" => "")
                offset = Minute(parse(Int, digits[1:2]) * 60 + parse(Int, digits[3:4]))
                dt -= sign * offset
            end
            return _in_range(dt) ? dt : nothing
        end
    end
    if value isa Real
        for divisor in (1, 1_000, 1_000_000)
            secs = value / divisor
            isfinite(secs) || continue
            lo, hi = datetime2unix(_TS_MIN), datetime2unix(_TS_MAX)
            lo <= secs < hi && return unix2datetime(secs)
        end
    end
    return nothing
end

"First configured field that is present and parses as a timestamp: (DateTime, field) or (nothing, nothing)."
function extract_timestamp(envelope, fields)
    for dotted in fields
        dt = parse_timestamp(get_path(envelope, dotted))
        dt === nothing || return (dt, String(dotted))
    end
    return (nothing, nothing)
end
