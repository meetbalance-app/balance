"""The base currency in the API (#1850, ADR-0045 decision 6, plan #1811 point 7).

EVERY ANSWER WITH A BASE AMOUNT NAMES ITS BASE. An installation's figures that fold amounts
together are in its base currency (#1851), which is the euro for every installation that existed
and the country's currency for a new one. An answer that carries such a figure says which, in
`base_currency` (`BASE_CURRENCY_DESCRIPTION`), so an API-key user (a phone shortcut, a script)
never has to assume the euro. An answer that is a list carries it on each item.

THE `_EUR` NAMES BECOME `_BASE`, AND THE OLD NAME STAYS ONE RELEASE (the owner's choice 3). The
nine fields named after the euro held the base all along; renaming them breaks a key user's
script, so a model that renamed one also sends the old name beside the new one, with the same
value, until `EUR_NAMES_SENT_UNTIL` (`EurNamesKept`). The OpenAPI document names both, the old one
marked deprecated with its end, and a request still accepts the old name where a request carried
one (a field's `validation_alias`). The contract step after that release (#1852) deletes this
mixin and the aliases.
"""

from __future__ import annotations

from typing import Any, ClassVar

from pydantic import (
    BaseModel,
    GetJsonSchemaHandler,
    SerializerFunctionWrapHandler,
    model_serializer,
)
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema

#: The last release that sends the old `_eur` names; the release after it sends only the new ones.
EUR_NAMES_SENT_UNTIL = "v1.0.0"

BASE_CURRENCY_DESCRIPTION = (
    "ISO 4217: the installation's base currency, the one every figure in this answer that folds "
    "amounts together is in (#1850). EUR for an installation that existed before #1851; chosen "
    "from the country at the first start otherwise, and fixed once the ledger has data."
)


class EurNamesKept(BaseModel):
    """A model that renamed its `_eur` fields and still sends the old names, for one release.

    `_eur_names` maps each old name to the new one. The serializer copies the new field's value
    under the old name; the JSON schema adds the old name as a deprecated property with the same
    schema, so the OpenAPI document names both.
    """

    _eur_names: ClassVar[dict[str, str]] = {}

    # NO RETURN ANNOTATION, ON PURPOSE: pydantic reads a wrap serializer's annotation as the shape
    # of the output, and `dict[str, Any]` (or `Any`) replaced the model's schema in the OpenAPI
    # document with a bare object (measured). Without one, the fields' own schema stands.
    @model_serializer(mode="wrap")
    def _send_eur_names(self, handler: SerializerFunctionWrapHandler):
        data = handler(self)
        for old, new in self._eur_names.items():
            if new in data:
                data[old] = data[new]
        return data

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        schema = handler(core_schema)
        target = handler.resolve_ref_schema(schema)
        properties: dict[str, Any] = target.get("properties", {})
        required: list[str] = target.get("required", [])
        for old, new in cls._eur_names.items():
            if new not in properties:
                continue
            alias = {key: value for key, value in properties[new].items() if key != "title"}
            if handler.mode == "serialization":
                alias["description"] = (
                    f"The old name of `{new}`, sent beside it with the same value for one release: "
                    f"up to and including {EUR_NAMES_SENT_UNTIL}, gone in the release after it. "
                    f"Read `{new}`."
                )
            else:
                alias["description"] = (
                    f"The old name of `{new}`, taken in its place for one release: up to and "
                    f"including {EUR_NAMES_SENT_UNTIL}, refused in the release after it. Send `{new}`."
                )
            alias["deprecated"] = True
            properties[old] = alias
            # Sent whenever the new name is; a request may carry either, so neither is required.
            if handler.mode == "serialization" and new in required and old not in required:
                required.append(old)
        return schema
