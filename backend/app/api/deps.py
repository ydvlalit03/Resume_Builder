from typing import Annotated, cast

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.compiler_client import Compiler
from app.adapters.db.repo import (
    AIRepository,
    ApplicationRepository,
    JobRepository,
    MetricRepository,
    ResumeRepository,
    TailorRepository,
)
from app.adapters.github_client import GitHubClient
from app.adapters.job_sources import JobSource, load_boards, load_yc
from app.adapters.llm_client import LLMClient
from app.adapters.pdf_cache import PdfCache
from app.config import Settings, get_settings
from app.db import get_session
from app.domain.jobs import JobQuery
from app.services.ai_service import AIService
from app.services.compile_service import CompileService
from app.services.job_fetch_service import JobFetchService
from app.services.match_service import MatchService
from app.services.render_service import RenderService, get_render_service
from app.services.tailor_service import TailorService
from app.services.template_registry import TemplateRegistry, get_template_registry

SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def get_resume_repo(
    session: SessionDep,
) -> ResumeRepository:
    return ResumeRepository(session)


async def get_metric_repo(session: SessionDep) -> MetricRepository:
    return MetricRepository(session)


async def get_ai_repo(session: SessionDep) -> AIRepository:
    return AIRepository(session)


async def get_application_repo(session: SessionDep) -> ApplicationRepository:
    return ApplicationRepository(session)


async def get_job_repo(session: SessionDep) -> JobRepository:
    return JobRepository(session)


async def get_tailor_repo(session: SessionDep) -> TailorRepository:
    return TailorRepository(session)


def get_compiler(request: Request) -> Compiler:
    """The compiler client created at startup (see lifespan in main.py)."""
    return cast(Compiler, request.app.state.compiler)


def get_pdf_cache(request: Request) -> PdfCache:
    return cast(PdfCache, request.app.state.pdf_cache)


def get_github(request: Request) -> GitHubClient:
    return cast(GitHubClient, request.app.state.github)


def get_llm(request: Request) -> LLMClient:
    return cast(LLMClient, request.app.state.llm)


ResumeRepoDep = Annotated[ResumeRepository, Depends(get_resume_repo)]
MetricRepoDep = Annotated[MetricRepository, Depends(get_metric_repo)]
AIRepoDep = Annotated[AIRepository, Depends(get_ai_repo)]
ApplicationRepoDep = Annotated[ApplicationRepository, Depends(get_application_repo)]
TailorRepoDep = Annotated[TailorRepository, Depends(get_tailor_repo)]
JobRepoDep = Annotated[JobRepository, Depends(get_job_repo)]
TemplateRegistryDep = Annotated[TemplateRegistry, Depends(get_template_registry)]
RenderServiceDep = Annotated[RenderService, Depends(get_render_service)]
CompilerDep = Annotated[Compiler, Depends(get_compiler)]
PdfCacheDep = Annotated[PdfCache, Depends(get_pdf_cache)]
LLMDep = Annotated[LLMClient, Depends(get_llm)]
GitHubDep = Annotated[GitHubClient, Depends(get_github)]


def get_compile_service(
    renderer: RenderServiceDep, cache: PdfCacheDep, compiler: CompilerDep
) -> CompileService:
    return CompileService(renderer, cache, compiler)


CompileServiceDep = Annotated[CompileService, Depends(get_compile_service)]


def get_ai_service(
    llm: LLMDep,
    repo: AIRepoDep,
    registry: TemplateRegistryDep,
    github: GitHubDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> AIService:
    return AIService(llm, repo, registry, github, daily_cap=settings.ai_daily_call_cap)


AIServiceDep = Annotated[AIService, Depends(get_ai_service)]


def get_match_service(
    llm: LLMDep, repo: AIRepoDep, settings: Annotated[Settings, Depends(get_settings)]
) -> MatchService:
    return MatchService(llm, repo, daily_cap=settings.ai_daily_call_cap)


MatchServiceDep = Annotated[MatchService, Depends(get_match_service)]


def get_tailor_service(
    llm: LLMDep,
    ai_repo: AIRepoDep,
    repo: TailorRepoDep,
    registry: TemplateRegistryDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> TailorService:
    return TailorService(llm, ai_repo, repo, registry, daily_cap=settings.ai_daily_call_cap)


TailorServiceDep = Annotated[TailorService, Depends(get_tailor_service)]


def get_job_sources(request: Request) -> list[JobSource]:
    return cast(list[JobSource], request.app.state.job_sources)


def build_job_fetch_service(
    sources: list[JobSource], repo: JobRepository, settings: Settings
) -> JobFetchService:
    """Also used by the scheduler (main.py), which has no request."""
    return JobFetchService(sources, repo, load_boards(), load_yc(), job_query(settings))


def job_query(settings: Settings) -> JobQuery:
    # Store every level; GET /jobs filters. Keywords and places come from settings.
    return JobQuery(
        keywords=tuple(settings.jobs_keywords),
        levels=frozenset({"intern", "entry", "unspecified", "senior"}),
        locations=tuple(settings.jobs_locations),
    )


def get_job_fetch_service(
    sources: Annotated[list[JobSource], Depends(get_job_sources)],
    repo: JobRepoDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> JobFetchService:
    return build_job_fetch_service(sources, repo, settings)


JobFetchServiceDep = Annotated[JobFetchService, Depends(get_job_fetch_service)]
