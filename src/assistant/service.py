"""Read-only retrieval; validate source identity and bound the displayed reply.

These checks do not prove semantic correctness or prevent every hallucination.
"""

from dataclasses import dataclass
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from src.knowledge_base import FileSearchError
from src.knowledge_base.query import query_store
from src.knowledge_base.verification import resolve_citations

from .config import SYSTEM_PROMPT

REFUSAL = "I couldn't find sufficient support in the uploaded OptiSigns documentation to answer that question."
URL_LINE = re.compile(r'^\s*(?:[-*•]\s+)?Article URL:\s*(\S+)\s*$', re.M)


def load_catalog(paths: list[Path], store_name: str) -> dict:
    """Load ACTIVE identities from local ingestion reports; never upload/create."""
    if not re.fullmatch(r'fileSearchStores/[A-Za-z0-9_-]+', store_name or ''):
        raise FileSearchError("Configure an existing GEMINI_FILE_SEARCH_STORE_NAME")
    records = {}
    identities = {}
    for path in paths:
        try:
            report = json.loads(Path(path).read_text(encoding='utf-8'))
            if report['store_name'] != store_name or not isinstance(report['files'], list):
                raise ValueError
            for item in report['files']:
                if item['status'] != 'ACTIVE':
                    continue
                article_id, url, digest = item['id'], item['article_url'], item['sha256']
                parsed = urlsplit(url)
                if (type(article_id) is not int or article_id <= 0
                        or parsed.scheme != 'https' or parsed.netloc != 'support.optisigns.com'
                        or parsed.query or parsed.fragment
                        or not re.fullmatch(rf'/hc/[a-z0-9-]+/articles/{article_id}(?:-[A-Za-z0-9_-]+)?/?', parsed.path)
                        or not re.fullmatch(r'[a-f0-9]{64}', digest)
                        or item['display_name'] != f'optibot-sha256-{digest}.md'
                        or not item['document_name'].startswith(store_name + '/documents/')
                        or not re.fullmatch(r'[A-Za-z0-9_-]+', item['document_name'].rsplit('/', 1)[-1])):
                    raise ValueError
                for identity in (item['display_name'], item['document_name']):
                    if identity in identities and identities[identity] != (article_id, url):
                        raise ValueError
                    identities[identity] = (article_id, url)
                if article_id in records and records[article_id] != item:
                    # First/rerun reports may differ in disposition, but not identity.
                    old = records[article_id]
                    if any(old[k] != item[k] for k in ('article_url', 'sha256', 'document_name')):
                        raise ValueError
                records[article_id] = item
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise FileSearchError("Invalid, conflicting, or wrong-Store ingestion catalog") from None
    if not records:
        raise FileSearchError("Catalog must contain ACTIVE real Article identities")
    return {'store_name': store_name, 'files': list(records.values())}


@dataclass(frozen=True)
class AssistantReply:
    answer: str
    article_urls: list[str]
    citations: list[dict]
    model_issues: list[str]
    raw_answer: str


def format_issues(answer: str, allowed_urls: list[str]) -> list[str]:
    """Check visible bullet count and every requested Article URL line."""
    # Code fence contents are not list items.
    visible = re.sub(r'(?ms)^\s*(`{3,}|~{3,}).*?^\s*\1\s*$', '', answer)
    bullets = re.findall(r'^\s*(?:[-*+•]|\d+[.)])\s+', visible, re.M)
    urls = URL_LINE.findall(answer)
    issues = []
    if len(bullets) > 5:
        issues.append('More than five bullet points')
    if len(urls) > 3 or len(set(urls)) != len(urls):
        issues.append('Too many or duplicate Article URL lines')
    if (any(url not in allowed_urls for url in urls)
            or answer.count('Article URL:') != len(urls)):
        issues.append('Unverified or malformed Article URL')
    return issues


def compact_flat_steps(answer: str) -> str:
    """Combine overflow flat steps without truncating or generating instructions.

    Leave code/nested lists alone: changing their structure could change meaning.
    """
    if re.search(r'```|~~~|^ +(?:[-*+•]|\d+[.)])\s+', answer, re.M):
        return answer
    matches = list(re.finditer(r'^(?:[-*+•]|\d+[.)])\s+([^\n]+)', answer, re.M))
    if len(matches) <= 5:
        return answer
    # Only compact adjacent single-line items, not separate lists or paragraphs.
    if any(answer[a.end():b.start()].strip() for a, b in zip(matches, matches[1:])):
        return answer
    combined = '\n'.join('- ' + m[1] for m in matches[:4])
    combined += '\n- ' + ' '.join(m[1] for m in matches[4:])
    return answer[:matches[0].start()] + combined + answer[matches[-1].end():]


def ask_assistant(client, catalog: dict, question: str) -> AssistantReply:
    """Query once with the exact prompt; fail closed on missing/unknown sources."""
    if not isinstance(question, str) or not question.strip():
        raise FileSearchError("Question must not be empty")
    result = query_store(client, catalog['store_name'], question.strip(), system_instruction=SYSTEM_PROMPT)
    citations = resolve_citations(result.citations, catalog)
    if not citations or any(c['article_url'] is None for c in citations):
        return AssistantReply(REFUSAL, [], citations, ['Missing or unresolved file citations'], result.answer)
    all_urls = list(dict.fromkeys(c['article_url'] for c in citations))
    # A verified Markdown source label is presentation, not an invalid citation.
    # Keep unknown/mismatched targets intact so format validation still rejects them.
    normalized = re.sub(
        r'\[Article URL:\s*(https://[^\s\]]+)\]\((https://[^\s)]+)\)',
        lambda m: '[Documentation](' + m[2] + ')' if m[1] == m[2] and m[2] in all_urls else m[0],
        result.answer,
    )
    normalized = compact_flat_steps(normalized)
    issues = format_issues(normalized, all_urls)
    urls = all_urls[:3]
    # Keep every native citation in diagnostics, but display at most three sources.
    # Link-only fallback avoids silently truncating a long procedure.
    body = 'Please see the documentation for details.' if issues else URL_LINE.sub('', normalized).strip()
    if not body:
        body = 'Please see the documentation for details.'
    answer = body + '\n\n' + '\n'.join('Article URL: ' + url for url in urls)
    return AssistantReply(answer, urls, citations, issues, result.answer)
