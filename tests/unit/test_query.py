"""Interactions request arguments, answers, and structured file citations."""

from types import SimpleNamespace as Obj

from dotenv import load_dotenv
import pytest

from src.knowledge_base import FileSearchError
from src.knowledge_base.query import Citation, QueryResult, query_store

STORE = "fileSearchStores/unit-store"
QUESTION = "What is the recovery code in the test article?"


def response(answer="Recovery code from the fixture.", annotations=None):
    return Obj(output_text=answer, steps=[
        Obj(type="model_output", content=[Obj(type="text", annotations=annotations)]),
    ])


def test_reads_model_loaded_from_temporary_env_and_sends_correct_tool(client, tmp_path):
    env = tmp_path / ".env"
    env.write_text("GEMINI_MODEL=unit-configured-model\n", encoding="utf-8")
    load_dotenv(env)
    client.interactions.create.return_value = response()

    result = query_store(client, STORE, QUESTION)

    client.interactions.create.assert_called_once_with(
        model="unit-configured-model", input=QUESTION,
        tools=[{"type": "file_search", "file_search_store_names": [STORE]}],
    )
    assert result == QueryResult("Recovery code from the fixture.", [])


@pytest.mark.parametrize("model", [None, "", "   "])
def test_uses_default_model_when_unconfigured_or_blank(client, monkeypatch, model):
    if model is not None:
        monkeypatch.setenv("GEMINI_MODEL", model)
    client.interactions.create.return_value = response()

    query_store(client, STORE, QUESTION)

    assert client.interactions.create.call_args.kwargs["model"] == "gemini-3.5-flash-lite"


def test_trims_model_environment_value(client, monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "  configured-model  ")
    client.interactions.create.return_value = response()

    query_store(client, STORE, QUESTION)

    assert client.interactions.create.call_args.kwargs["model"] == "configured-model"


def test_extracts_unique_file_citations_in_order_and_ignores_other_content(client):
    first = Obj(type="file_citation", file_name="article.md", source="First excerpt")
    second = Obj(type="file_citation", file_name="other.md", source="Second excerpt")
    client.interactions.create.return_value = Obj(output_text="An answer.", steps=[
        Obj(type="tool_result"),
        Obj(type="model_output", content=[
            Obj(type="image"),
            Obj(type="text", annotations=[first, Obj(type="url_citation"), first]),
        ]),
        Obj(type="model_output", content=[Obj(type="text", annotations=[second, first])]),
    ])

    result = query_store(client, STORE, QUESTION)

    assert result.answer == "An answer."
    assert result.citations == [Citation("article.md", "First excerpt"), Citation("other.md", "Second excerpt")]


@pytest.mark.parametrize("steps", [None, [], [Obj(type="model_output", content=None)],
                                   [Obj(type="model_output", content=[Obj(type="text", annotations=None)])]])
def test_answer_without_citations_is_returned_to_caller(client, steps):
    client.interactions.create.return_value = Obj(output_text="Uncited answer", steps=steps)

    result = query_store(client, STORE, QUESTION)

    assert result == QueryResult("Uncited answer", [])


def test_normalizes_missing_citation_fields(client):
    client.interactions.create.return_value = response(annotations=[
        Obj(type="file_citation", file_name=None, source=None),
    ])

    assert query_store(client, STORE, QUESTION).citations == [Citation("", "")]


@pytest.mark.parametrize("answer", [None, ""])
def test_raises_when_gemini_returns_no_answer(client, answer):
    client.interactions.create.return_value = response(answer=answer)

    with pytest.raises(FileSearchError, match="câu trả lời"):
        query_store(client, STORE, QUESTION)


def test_api_failure_is_propagated_for_runner_to_handle(client):
    error = RuntimeError("simulated API failure")
    client.interactions.create.side_effect = error

    with pytest.raises(RuntimeError) as caught:
        query_store(client, STORE, QUESTION)

    assert caught.value is error
