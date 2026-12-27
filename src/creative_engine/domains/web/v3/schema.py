"""Contracts shared by planning, rendering and the offline acceptance gate."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, computed_field

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class Memory(Frozen):
    concept: Text
    stage: Text
    lighting: Text
    material: Text
    typography: Text
    interaction: Text


class Interactions(Frozen):
    primary: Literal["#act"] = "#act"
    reverse: Literal["#undo", "#act"] = "#act"
    primary_change: Text
    secondary: Literal["#inspect"] = "#inspect"
    back: Literal["#back", "#inspect"] = "#inspect"
    secondary_change: Text


class V3CommissionPlan(Frozen):
    brief: Text
    output_locale: Text = "en"
    site_name: Text
    rejected_alternatives: tuple[Text, ...] = Field(min_length=2)
    creative_decision: Text
    medium: Text
    art_prompt: Text
    layout: Text
    typography: Text
    stage_selector: Text
    interactions: Interactions
    proof: Text
    memory: Memory


class Inspection(Frozen):
    passed: bool = Field(strict=True)
    defects: tuple[Text, ...] = ()


class Verification(Frozen):
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    measurements: tuple[dict, ...] = ()

    @computed_field
    @property
    def passed(self) -> bool:
        return not self.errors

    def rank(self, version: int):
        return self.passed, -len(self.errors), -len(self.warnings), -version
