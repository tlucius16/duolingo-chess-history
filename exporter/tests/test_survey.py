from __future__ import annotations

import dataclasses

from conftest import make_envelope
from duochess.store import atomic_write_json
from duochess.survey import format_report, survey


def test_survey_of_consistent_data(synthetic_store, mapping):
    report = survey(synthetic_store, mapping)
    assert report["matches"] == 5
    assert report["paths"]["detail.match.outcome"]["string_values"] == {"white": 3, "black": 1, "draw": 1}
    assert report["paths"]["detail.match.moveTimestamps[]"]["timestamp_like"]["count"] > 5
    assert report["with_configured_timestamp"] == 5
    assert report["paths"]["detail.match.moveHistory[]"]["string_values"] is None   # never listed
    chk = report["mapping_check"]
    assert chk["'white'"] == {"mapped_to": "1-0", "proven_consistent": 1, "proven_contradicting": 0,
                              "unprovable": 2, "list_agrees": 3, "list_disagrees": 0}
    assert report["outcome_vs_list_result"]["'draw'"] == {"1/2-1/2": 1}
    assert report["user_color_mismatch"] == []
    assert chk["'black'"]["proven_consistent"] == 1
    assert chk["'draw'"]["proven_consistent"] == 1                                 # stalemate
    assert report["board_fen"] == {"checked": 5, "mismatched": 0}
    text = format_report(report)
    assert "RESULT: no contradictions; the mapping is marked verified" in text
    assert "detail.match.moveTimestamps[]" in text and "NOT in timestamp_fields" not in text
    assert "give a date for 5/5 matches" in text


def test_survey_flags_wrong_mapping(synthetic_store, mapping):
    swapped = dataclasses.replace(mapping, outcome_map={"white": "0-1", "black": "1-0", "draw": "1/2-1/2"})
    report = survey(synthetic_store, swapped)
    assert report["mapping_check"]["'white'"]["proven_contradicting"] == 1
    assert "CONTRADICTED" in format_report(report)
    assert "does NOT fit" in format_report(report)


def test_survey_flags_a_list_result_that_disagrees(synthetic_store, mapping, games):
    # The board cannot prove a resignation, but the list's result can contradict the mapping.
    env = make_envelope("r", games["en_passant_castle"]["uci"], color="black", outcome="white",
                        summary={"result": "win", "userColor": "black"})
    atomic_write_json(synthetic_store.path_for("r"), env)
    report = survey(synthetic_store, mapping)
    assert report["mapping_check"]["'white'"]["list_disagrees"] == 1
    assert "CONTRADICTED" in format_report(report)


def test_survey_flags_user_color_mismatch(synthetic_store, mapping, games):
    env = make_envelope("c", games["fools_mate"]["uci"], color="white", outcome="black",
                        summary={"result": "win", "userColor": "black"})
    atomic_write_json(synthetic_store.path_for("c"), env)
    report = survey(synthetic_store, mapping)
    assert report["user_color_mismatch"] == ["c.json"]
    assert "does NOT fit" in format_report(report)


def test_survey_flags_unmapped_values(synthetic_store, mapping, games):
    atomic_write_json(synthetic_store.path_for("x"), make_envelope("x", games["fools_mate"]["uci"], outcome="LOSS"))
    text = format_report(survey(synthetic_store, mapping))
    assert "'LOSS' -> None: NOT MAPPED" in text


def test_survey_of_empty_store(store, mapping):
    assert "Nothing to survey" in format_report(survey(store, mapping))
