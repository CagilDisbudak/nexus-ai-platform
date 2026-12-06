"""Schema base classes shared by NexusAI FastAPI services (see docs/api/conventions.md)."""

from __future__ import annotations

from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, ValidationInfo, field_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PartialUpdate(Strict):
    """Base of PATCH bodies: omitted fields keep their value and ``null`` clears a field.

    ``null`` is accepted only for the fields in ``nullable_fields``. Elsewhere it is a validation error
    naming the field, instead of being silently ignored.
    """

    nullable_fields: ClassVar[frozenset[str]] = frozenset()

    @field_validator("*")
    @classmethod
    def _null_only_where_clearable(cls, value: Any, info: ValidationInfo) -> Any:
        if value is None and info.field_name not in cls.nullable_fields:
            raise ValueError("This field cannot be null; omit it to keep the current value.")
        return value

    def changes(self, *, exclude: set[str] | None = None) -> dict[str, Any]:
        """The fields present in the request body, including explicit nulls."""
        return self.model_dump(exclude_unset=True, exclude=exclude)
