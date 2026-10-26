"""The eval script (T3.9) stays runnable: valid cases, and one case through the pipeline."""

from pydantic import TypeAdapter

from app.adapters.github_client import GitHubClient
from app.domain.ai_inputs import BulletInput, TextInput
from app.services.ai_service import AIService
from app.services.template_registry import TemplateRegistry
from scripts.eval_bullets import MemoryAIRepository, load_cases, report, run_case
from tests.fakes import FakeLLMClient


def test_every_case_is_a_valid_api_input() -> None:
    cases = load_cases(None)
    assert 15 <= len(cases) <= 20
    adapter: TypeAdapter[BulletInput] = TypeAdapter(BulletInput)
    for case in cases:
        adapter.validate_python(case["input"])
        assert case["title"]


async def test_a_case_runs_through_the_real_pipeline(github: GitHubClient) -> None:
    llm = FakeLLMClient()
    answer = {
        "bullets": [
            "Built a delay classifier with SMOTE balancing and SHAP explanations.",
            "Engineered features from schedules, improving recall by 35%.",
            "Analysed airline delays with XGBoost on AWS.",
        ]
    }
    llm.answer(answer, answer)
    repo = MemoryAIRepository()
    service = AIService(llm, repo, TemplateRegistry(), github, daily_cap=10**9)
    case = {"id": "flight", "title": "Flight delay prediction"}
    spec = TextInput(text="Predicted airline delays with SMOTE balancing and SHAP explainability.")

    result = await run_case(service, repo, case, spec)

    assert result.ok
    assert result.attempts == 2  # XGBoost/AWS were not in the input: one re-prompt
    assert result.number_fixes == 1
    assert sorted(result.tech_fixes) == ["AWS", "XGBoost"]
    summary = report([result], "fake-llm", show=False)
    assert summary["bullets"] == 3
    assert summary["reprompt_rate"] == 1.0
