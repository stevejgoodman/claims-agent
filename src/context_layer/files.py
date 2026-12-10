"""The context layer's seven files, read once when this module is imported, and the
lookups over them. Every answer holds its sources: the files its content came from,
each with that file's system, owner and review date, so a search that finds nothing
has none. It reads only `context/` and writes nothing."""

import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel

FOLDER = Path(__file__).resolve().parents[2] / "context"
FRONT_MATTER = "---\n"
HEADING = re.compile(r"^## (\d+)\. (.+)$", re.MULTILINE)
PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
RESULTS = 5

DocumentName = Literal["policy_wording", "claims_manual"]
RecordName = Literal["claim", "policy", "previous_claim"]
PlanName = Literal["economy", "premium", "first"]

TITLES: dict[DocumentName, str] = {
    "policy_wording": "Policy wording",
    "claims_manual": "Claims manual",
}
FILES: dict[DocumentName, str] = {
    "policy_wording": "policy_wording.md",
    "claims_manual": "claims_manual.md",
}
GLOSSARY = "glossary.yaml"
DATA_DICTIONARY = "data_dictionary.yaml"
PLANS = "plans.yaml"
CLAIM_RULES = "claim_rules.yaml"
REFERENCE_DATA = "reference_data.yaml"


class Refused(Exception):
    """A lookup the context layer can't answer, with a plain sentence saying why."""


class Source(BaseModel):
    """The file an answer came from, with that file's system, owner and review date."""

    file: str
    system: str
    owner: str
    reviewed: str


class TermAnswer(BaseModel):
    """A term the policy wording defines."""

    term: str
    definition: str
    sections: list[int]
    sources: list[Source]


class FieldsAnswer(BaseModel):
    """What each field of a record means."""

    record: str
    description: str
    source_system: str
    fields: list[dict[str, Any]]
    sources: list[Source]


class PlanAnswer(BaseModel):
    """A plan's limits, waiting periods and deductible, with the add-ons."""

    plan: dict[str, Any]
    deductible_applies_to: list[str]
    add_ons: list[dict[str, Any]]
    sources: list[Source]


class RulesAnswer(BaseModel):
    """The rules claims operations applies to every claim."""

    rules: list[dict[str, Any]]
    sources: list[Source]


class ReferenceFact(BaseModel):
    """One fact from outside InsureCo, under its topic."""

    topic: str
    fact: str


class ReferenceAnswer(BaseModel):
    """The outside facts that contain every word of a search."""

    query: str
    facts: list[ReferenceFact]
    sources: list[Source]


class SectionHit(BaseModel):
    """A section of a document that contains a search's words."""

    document: DocumentName
    number: int
    title: str
    excerpt: str


class DocumentsAnswer(BaseModel):
    """The sections of the wording and the manual that contain every word of a
    search."""

    query: str
    hits: list[SectionHit]
    sources: list[Source]


class SectionAnswer(BaseModel):
    """One numbered section of a document, in full."""

    document: DocumentName
    document_title: str
    version: str
    number: int
    title: str
    text: str
    sources: list[Source]


class Section(BaseModel):
    """One numbered section of a document."""

    number: int
    title: str
    text: str


class Document(BaseModel):
    """A document's sections, its version and its file's source."""

    version: str
    source: Source
    sections: dict[int, Section]


def file_source(file: str, source: dict[str, str]) -> Source:
    """A file's source as an answer names it."""
    return Source(file=file, **source)


def read_yaml(file: str) -> tuple[dict[str, Any], Source]:
    """Read one of the YAML files, with its source."""
    data = yaml.safe_load((FOLDER / file).read_text(encoding="utf-8"))
    return data, file_source(file, data["source"])


def split_sections(body: str) -> dict[int, Section]:
    """Split a document's body at its numbered headings into its sections."""
    headings = list(HEADING.finditer(body))
    ends = [heading.start() for heading in headings[1:]] + [len(body)]
    return {
        int(heading[1]): Section(
            number=int(heading[1]),
            title=heading[2],
            text=body[heading.end() : end].strip(),
        )
        for heading, end in zip(headings, ends, strict=True)
    }


def read_document(name: DocumentName) -> Document:
    """Read a document: its front matter's source and version, then its sections."""
    file = FILES[name]
    text = (FOLDER / file).read_text(encoding="utf-8")
    _, front, body = text.split(FRONT_MATTER, 2)
    meta = yaml.safe_load(front)
    return Document(
        version=str(meta["version"]),
        source=file_source(file, meta["source"]),
        sections=split_sections(body),
    )


GLOSSARY_DATA, GLOSSARY_SOURCE = read_yaml(GLOSSARY)
DICTIONARY_DATA, DICTIONARY_SOURCE = read_yaml(DATA_DICTIONARY)
PLANS_DATA, PLANS_SOURCE = read_yaml(PLANS)
RULES_DATA, RULES_SOURCE = read_yaml(CLAIM_RULES)
REFERENCE_DATA_DATA, REFERENCE_SOURCE = read_yaml(REFERENCE_DATA)
DOCUMENTS: dict[DocumentName, Document] = {name: read_document(name) for name in FILES}


def words(query: str) -> list[str]:
    """A search's words, lowercased."""
    return re.findall(r"[a-z0-9$]+", query.lower())


def has_every(text: str, wanted: list[str]) -> bool:
    """Whether the text contains every wanted word."""
    found = set(re.findall(r"[a-z0-9$]+", text.lower()))
    return bool(wanted) and all(word in found for word in wanted)


def lookup_term(term: str) -> TermAnswer:
    """Look up a term the policy wording defines, ignoring case."""
    terms = GLOSSARY_DATA["terms"]
    for entry in terms:
        if entry["term"].lower() == term.strip().lower():
            return TermAnswer(
                term=entry["term"],
                definition=entry["definition"].strip(),
                sections=entry["sections"],
                sources=[GLOSSARY_SOURCE],
            )
    known = ", ".join(entry["term"] for entry in terms)
    raise Refused(f'The glossary doesn\'t define "{term}". It defines: {known}.')


def describe_fields(record: RecordName) -> FieldsAnswer:
    """Describe a record the agent reads and the meaning of each of its fields."""
    for entry in DICTIONARY_DATA["records"]:
        if entry["record"] == record:
            return FieldsAnswer(
                record=record,
                description=entry["description"].strip(),
                source_system=entry["source_system"],
                fields=entry["fields"],
                sources=[DICTIONARY_SOURCE],
            )
    known = ", ".join(entry["record"] for entry in DICTIONARY_DATA["records"])
    raise Refused(f'The data dictionary has no record "{record}". It has: {known}.')


def get_plan(plan: PlanName) -> PlanAnswer:
    """Get a plan's limits, waiting periods and deductible, and the add-ons."""
    for entry in PLANS_DATA["plans"]:
        if entry["plan"] == plan:
            return PlanAnswer(
                plan=entry,
                deductible_applies_to=PLANS_DATA["deductible_applies_to"],
                add_ons=PLANS_DATA["add_ons"],
                sources=[PLANS_SOURCE],
            )
    known = ", ".join(entry["plan"] for entry in PLANS_DATA["plans"])
    raise Refused(f'There is no plan "{plan}". The plans are: {known}.')


def get_claim_rules() -> RulesAnswer:
    """Get the rules claims operations applies to every claim."""
    return RulesAnswer(rules=RULES_DATA["rules"], sources=[RULES_SOURCE])


def search_reference_data(query: str) -> ReferenceAnswer:
    """Find the outside facts that contain every word of the query."""
    wanted = words(query)
    facts = [
        ReferenceFact(topic=topic["topic"], fact=" ".join(fact.split()))
        for topic in REFERENCE_DATA_DATA["topics"]
        for fact in topic["facts"]
        if has_every(fact, wanted)
    ]
    return ReferenceAnswer(
        query=query, facts=facts, sources=[REFERENCE_SOURCE] if facts else []
    )


def excerpt_of(text: str, wanted: list[str]) -> str:
    """The first paragraph of a section that contains any of the wanted words."""
    for paragraph in PARAGRAPH_BREAK.split(text):
        if any(word in words(paragraph) for word in wanted):
            return paragraph.strip()
    return text[:300]


def search_documents(query: str) -> DocumentsAnswer:
    """Find the sections of the wording and the manual that contain every word."""
    wanted = words(query)
    hits = [
        SectionHit(
            document=name,
            number=section.number,
            title=section.title,
            excerpt=excerpt_of(section.text, wanted),
        )
        for name, document in DOCUMENTS.items()
        for section in document.sections.values()
        if has_every(f"{section.title} {section.text}", wanted)
    ][:RESULTS]
    found = {hit.document for hit in hits}
    sources = [DOCUMENTS[name].source for name in DOCUMENTS if name in found]
    return DocumentsAnswer(query=query, hits=hits, sources=sources)


def read_section(document: DocumentName, number: int) -> SectionAnswer:
    """Read one numbered section of the policy wording or the claims manual."""
    source = DOCUMENTS[document]
    section = source.sections.get(number)
    if section is None:
        known = ", ".join(str(n) for n in source.sections)
        raise Refused(
            f"The {TITLES[document].lower()} has no section {number}. "
            f"Its sections are numbered {known}."
        )
    return SectionAnswer(
        document=document,
        document_title=TITLES[document],
        version=source.version,
        number=number,
        title=section.title,
        text=section.text,
        sources=[source.source],
    )
