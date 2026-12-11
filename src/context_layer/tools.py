"""The seven lookups by name: the one list that the direct route, the context
Lambda and the Gateway's tool schema all read."""

from collections.abc import Callable

from pydantic import BaseModel

from context_layer import files

LOOKUPS: dict[str, Callable[..., BaseModel]] = {
    lookup.__name__: lookup
    for lookup in (
        files.lookup_term,
        files.describe_fields,
        files.get_plan,
        files.get_claim_rules,
        files.search_reference_data,
        files.search_documents,
        files.read_section,
    )
}
