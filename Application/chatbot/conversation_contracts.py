from __future__ import annotations

from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from Application.tool_runtime.contracts import FrozenContract


class ConversationCreate(FrozenContract):
    model_config = ConfigDict(frozen=True, extra="forbid")

    panel_instance_id: str = Field(min_length=1, max_length=120)
    generation: int = Field(ge=1)
    assistant_mode: str = "custom"
    approval_mode: str = "ask"
    selected_client_id: str = ""
    topbar_periods: tuple[str, ...] = ()


class ConversationTurn(FrozenContract):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["message", "clarification_response", "confirmation_response"]
    interaction_id: str = Field(min_length=1, max_length=120)
    turn_id: str = Field(min_length=1, max_length=120)
    parent_turn_id: str = ""
    pending_response_id: str = ""
    expected_context_revision: int = Field(ge=0)
    message: str = Field(default="", max_length=1200)
    selected_choice_id: str = ""
    confirmed: bool | None = None
    assistant_mode: str = "custom"
    approval_mode: str = "ask"
    workspace_client_id: str = ""
    topbar_periods: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_variant(self) -> "ConversationTurn":
        if self.kind == "message" and not self.message.strip():
            raise ValueError("A message is required.")
        if self.kind == "clarification_response" and not (
            self.selected_choice_id or self.message.strip()
        ):
            raise ValueError("A clarification choice is required.")
        if self.kind == "confirmation_response" and self.confirmed is None:
            raise ValueError("A confirmation decision is required.")
        return self
