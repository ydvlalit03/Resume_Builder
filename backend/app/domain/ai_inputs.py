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


class GitHubInput(_Input):
    """A repo URL. Its README, languages, files and commits become the facts (T3.5)."""

    type: Literal["github"] = "github"
    url: str = Field(..., min_length=1, max_length=300)
    notes: str | None = Field(
        default=None, max_length=1000, description="Optional: your part in it, results"
    )


class QAInput(_Input):
    """Guided questions for users who find a blank text box hard (T3.5)."""

    type: Literal["qa"] = "qa"
    what: str = Field(..., min_length=5, max_length=1000, description="What did you build?")
    tech: str = Field(default="", max_length=500, description="Which tools and languages?")
    result: str = Field(default="", max_length=1000, description="What happened because of it?")
    numbers: str = Field(default="", max_length=500, description="Any numbers: users, speed...")

    def facts(self) -> str:
        lines = [f"What I built: {self.what}"]
        if self.tech:
            lines.append(f"Technologies: {self.tech}")
        if self.result:
            lines.append(f"Result: {self.result}")
        if self.numbers:
            lines.append(f"Numbers: {self.numbers}")
        return "\n".join(lines)


BulletInput = Annotated[TextInput | GitHubInput | QAInput, Field(discriminator="type")]
