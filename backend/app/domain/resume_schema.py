from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    HttpUrl,
    field_validator,
    model_validator,
)


class BaseSchemaModel(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True,
        validate_assignment=True,
        extra="forbid",
    )


class Link(BaseSchemaModel):
    id: str | None = None
    label: str = Field(..., min_length=1)
    url: HttpUrl


class Basics(BaseSchemaModel):
    name: str = Field(..., min_length=1)
    email: EmailStr
    phone: str = Field(..., min_length=1)
    location: str = Field(..., min_length=1)
    links: list[Link] = Field(default_factory=list)


class CGPAGrade(BaseSchemaModel):
    type: Literal["cgpa"] = "cgpa"
    value: float = Field(..., ge=0.0)
    scale: float = Field(default=10.0, gt=0.0)

    @model_validator(mode="after")
    def validate_value_le_scale(self) -> Self:
        if self.value > self.scale:
            raise ValueError(f"CGPA value ({self.value}) cannot exceed scale ({self.scale})")
        return self


class PercentageGrade(BaseSchemaModel):
    type: Literal["percentage"] = "percentage"
    value: float = Field(..., ge=0.0, le=100.0)


Grade = Annotated[CGPAGrade | PercentageGrade, Field(discriminator="type")]


class Education(BaseSchemaModel):
    id: str = Field(..., min_length=1)
    institution: str = Field(..., min_length=1)
    degree: str = Field(..., min_length=1)
    grade: Grade | None = None
    startYear: int = Field(..., ge=1900, le=2100)
    endYear: int | None = Field(default=None, ge=1900, le=2100)
    expected: bool = False

    @model_validator(mode="after")
    def validate_year_order(self) -> Self:
        if self.endYear is not None and self.endYear < self.startYear:
            raise ValueError(
                f"endYear ({self.endYear}) cannot be earlier than startYear ({self.startYear})"
            )
        return self


class Schooling(BaseSchemaModel):
    id: str = Field(..., min_length=1)
    level: str = Field(..., min_length=1)  # e.g., "X", "XII"
    board: str = Field(..., min_length=1)  # e.g., "CBSE", "ICSE"
    score: str = Field(..., min_length=1)  # e.g., "87%", "9.4 CGPA"
    year: int = Field(..., ge=1900, le=2100)


class Bullet(BaseSchemaModel):
    id: str = Field(..., min_length=1)
    text: str = Field(..., min_length=1)
    hidden: bool = False
    source: Literal["ai", "manual"] = "manual"


class Internship(BaseSchemaModel):
    id: str = Field(..., min_length=1)
    company: str = Field(..., min_length=1)
    role: str = Field(..., min_length=1)
    start: str = Field(..., min_length=1)
    end: str | None = None
    location: str | None = None
    bullets: list[Bullet] = Field(default_factory=list)


ProjectContext = Literal["course", "club", "hackathon", "personal"]


class Project(BaseSchemaModel):
    id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    context: ProjectContext | None = None
    contextDetail: str | None = None
    stack: list[str] = Field(default_factory=list)
    repo: HttpUrl | None = None
    liveUrl: HttpUrl | None = None
    start: str | None = None
    end: str | None = None
    bullets: list[Bullet] = Field(default_factory=list)

    @field_validator("repo", "liveUrl", mode="before")
    @classmethod
    def empty_str_to_none(cls, v: Any) -> Any:
        if v == "" or v is None:
            return None
        return v


class Position(BaseSchemaModel):
    id: str = Field(..., min_length=1)
    role: str = Field(..., min_length=1)
    org: str = Field(..., min_length=1)
    start: str | None = None
    end: str | None = None
    bullets: list[Bullet] = Field(default_factory=list)


class SkillCategory(BaseSchemaModel):
    id: str = Field(..., min_length=1)
    category: str = Field(..., min_length=1)
    items: list[str] = Field(default_factory=list)


class Achievement(BaseSchemaModel):
    id: str = Field(..., min_length=1)
    text: str = Field(..., min_length=1)


DEFAULT_SECTION_ORDER: list[str] = [
    "education",
    "internships",
    "projects",
    "skills",
    "positions",
    "achievements",
    "interests",
]


class Layout(BaseSchemaModel):
    order: list[str] = Field(default_factory=lambda: list(DEFAULT_SECTION_ORDER))
    hidden: list[str] = Field(default_factory=list)


class ResumeData(BaseSchemaModel):
    basics: Basics
    # Short professional summary shown under the header. ATS checkers flag its absence.
    # Always first when present; hide it per version with layout.hidden = ["summary"].
    summary: str | None = Field(default=None, max_length=400)
    education: list[Education] = Field(default_factory=list)
    schooling: list[Schooling] = Field(default_factory=list)
    internships: list[Internship] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    positions: list[Position] = Field(default_factory=list)
    skills: list[SkillCategory] = Field(default_factory=list)
    achievements: list[Achievement] = Field(default_factory=list)
    interests: list[str] = Field(default_factory=list)
    layout: Layout = Field(default_factory=Layout)

    @classmethod
    def export_schema(cls) -> dict[str, Any]:
        """Export the OpenAPI-compliant JSON schema for frontend type generation."""
        return cls.model_json_schema()
