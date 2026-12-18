"""Ask Gemini using its native File Search tool and extract file citations."""

from dataclasses import dataclass
import os

from google import genai

from . import FileSearchError


@dataclass(frozen=True)
class Citation:
    file_name: str
    source: str


@dataclass(frozen=True)
class QueryResult:
    answer: str
    citations: list[Citation]


def query_store(client: genai.Client, store_name: str, question: str, *,
                system_instruction: str | None = None) -> QueryResult:
    model = os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite"
    options = {"system_instruction": system_instruction} if system_instruction is not None else {}
    interaction = client.interactions.create(
        model=model,
        input=question,
        tools=[{"type": "file_search", "file_search_store_names": [store_name]}],
        **options,
    )
    answer = interaction.output_text or ""
    citations = []
    for step in interaction.steps or []:
        if step.type != "model_output":
            continue
        for block in step.content or []:
            if block.type != "text":
                continue
            for annotation in block.annotations or []:
                if annotation.type == "file_citation":
                    citation = Citation(annotation.file_name or "", str(annotation.source or ""))
                    if citation not in citations:
                        citations.append(citation)
    if not answer:
        raise FileSearchError("Gemini không trả về câu trả lời văn bản.")
    return QueryResult(answer, citations)
