"""Public output identity shared by UI and operation adapters."""
from pydantic import BaseModel, ConfigDict, Field


class OutputDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    file_id: str
    filename: str
    media_type: str
    byte_size: int = Field(ge=0)
