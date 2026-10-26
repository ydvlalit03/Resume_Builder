"""What the user gives the AI to write bullets from (HLD §6.3)."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TextInput(_Input):
    """Free text: "Built a RAG chatbot for sports queries using LangChain and Pathway"."""

    type: Literal["text"] = "text"
    text: str = Field(..., min_length=10, max_length=4000)

    def facts(self) -> str:
        return self.text


BulletInput = Annotated[TextInput, Field(discriminator="type")]
