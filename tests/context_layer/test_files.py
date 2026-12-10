import pytest

from context_layer import files
from context_layer.files import Refused


def one_source(answer, file, system, owner):
    assert [(s.file, s.system, s.owner) for s in answer.sources] == [
        (file, system, owner)
    ]
    assert answer.sources[0].reviewed


def test_lookup_term_names_its_source():
    answer = files.lookup_term("physician")
    assert "licensed medical doctor" in answer.definition
    assert answer.sections == [12]
    one_source(answer, "glossary.yaml", "The policy wording, version 2026.1", "Legal")


def test_lookup_term_refuses_an_unknown_term_with_the_known_ones():
    with pytest.raises(Refused, match="Carrier"):
        files.lookup_term("zeppelin")


def test_describe_fields_for_each_record():
    for record in ("claim", "policy", "previous_claim"):
        answer = files.describe_fields(record)
        assert answer.fields
        one_source(
            answer, "data_dictionary.yaml", "The data catalog", "Data governance"
        )


def test_describe_fields_refuses_an_unknown_record():
    with pytest.raises(Refused, match="no record"):
        files.describe_fields("customer")  # ty: ignore[invalid-argument-type]


def test_get_plan_with_add_ons_and_deductible_rule():
    answer = files.get_plan("premium")
    assert answer.plan["name"] == "InsureCo Premium"
    assert answer.deductible_applies_to == ["baggage", "emergency_medical"]
    assert {a["add_on"] for a in answer.add_ons} >= {"adventure_sports"}
    one_source(answer, "plans.yaml", "Policy administration", "Product")


def test_get_plan_refuses_an_unknown_plan():
    with pytest.raises(Refused, match="economy"):
        files.get_plan("platinum")  # ty: ignore[invalid-argument-type]


def test_get_claim_rules():
    answer = files.get_claim_rules()
    assert "filing_window" in {r["rule"] for r in answer.rules}
    one_source(
        answer, "claim_rules.yaml", "Claims operations", "Head of claims operations"
    )


def test_search_reference_data_needs_every_word():
    answer = files.search_reference_data("Marisol hurricane")
    assert [f.topic for f in answer.facts] == ["events"]
    assert "Marisol" in answer.facts[0].fact
    one_source(
        answer, "reference_data.yaml", "Outside data providers", "Claims operations"
    )
    assert files.search_reference_data("Marisol zzzz").facts == []


def test_a_search_that_finds_nothing_has_no_sources():
    assert files.search_reference_data("zzzz").sources == []
    assert files.search_documents("zzzz").sources == []
    assert files.search_reference_data("   ").facts == []


def test_search_documents_names_each_document_it_found_in():
    answer = files.search_documents("passport")
    assert answer.hits
    assert {s.file for s in answer.sources} <= {"policy_wording.md", "claims_manual.md"}
    assert {h.document for h in answer.hits} == {
        {"policy_wording.md": "policy_wording", "claims_manual.md": "claims_manual"}[
            s.file
        ]
        for s in answer.sources
    }
    assert all(h.excerpt for h in answer.hits)
    assert len(answer.hits) <= files.RESULTS


def test_read_section_14_of_the_manual_and_no_front_matter():
    answer = files.read_section("claims_manual", 14)
    assert answer.title == "Records"
    assert answer.version == "2026.2"
    assert answer.document_title == "Claims manual"
    one_source(
        answer, "claims_manual.md", "Claims operations", "Head of claims operations"
    )
    for document in files.DOCUMENTS.values():
        for section in document.sections.values():
            assert "system:" not in section.text
            assert "version:" not in section.text


def test_documents_split_at_numbered_headings():
    assert list(files.DOCUMENTS["claims_manual"].sections) == list(range(1, 15))
    assert list(files.DOCUMENTS["policy_wording"].sections) == list(range(1, 13))


def test_read_section_refuses_a_section_that_isnt_there():
    with pytest.raises(Refused, match="no section 99"):
        files.read_section("policy_wording", 99)
