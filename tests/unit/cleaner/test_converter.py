"""Content preservation across headings, lists, links, code, tables and media."""

from pathlib import Path
import re

import pytest

from src.cleaner import CleaningError
from src.cleaner.converter import article_filename, article_from_record, html_to_markdown, render_article

def test_removes_chrome_scripts_styles_ads_and_comments(structured_html):
    markdown = html_to_markdown(structured_html)
    for noise in ["Site navigation", "Article navigation", "dangerous_script", "article_style", "Advertisement noise", "Site footer", "comment noise", "Unrelated sidebar"]:
        assert noise not in markdown
    assert "Do not reset technical settings" in markdown
    assert not re.search(r"<(?:script|style|nav|footer|table)\b", markdown)


def test_preserves_all_heading_levels_and_fragment_targets(structured_html):
    markdown = html_to_markdown(structured_html)
    for level, title in enumerate(["Overview", "Setup", "Network", "Advanced", "Diagnostics", "Details"], 1):
        assert f"{'#' * level} {title}\n" in markdown
    assert '<a id="overview"></a>' in markdown
    assert "[overview](#overview)" in markdown


def test_preserves_relative_absolute_mailto_links_and_images(structured_html):
    markdown = html_to_markdown(structured_html)
    for expected in [
        "[relative guide](../guide?x=1&y=2)",
        "[external docs](https://example.com/docs?q=network&limit=30)",
        "[email support](mailto:support@example.com)",
        "![Setup screen](../screenshots/setup.png)",
        "[Setup tutorial](https://example.com/embed/tutorial)",
    ]:
        assert expected in markdown


def test_preserves_ordered_unordered_and_nested_lists(structured_html):
    markdown = html_to_markdown(structured_html)
    assert "3. Connect player" in markdown
    assert "4. Save settings" in markdown
    assert re.search(r"^ +\- Choose Wi-Fi$", markdown, re.M)
    assert re.search(r"^ {4,}\- Enter password$", markdown, re.M)
    assert "- PNG images" in markdown and "- MP4 videos" in markdown


def test_preserves_code_whitespace_language_and_literal_fences(structured_html):
    markdown = html_to_markdown(structured_html)
    expected = 'def run():\n    print("a | b")\n\n\n    # literal fence: ```\n    return "value_*"\n'
    assert f"````python\n{expected}````" in markdown
    assert '`--flag="a  b"`' in markdown
    assert "`443`" in markdown


def test_preserves_table_cells_and_escapes_pipe_values(structured_html):
    markdown = html_to_markdown(structured_html)
    assert "| Setting | Value |" in markdown
    assert "| --- | --- |" in markdown
    assert "| Timeout | `30 \\| 60` seconds |" in markdown
    assert "| Mode | Offline |" in markdown


def test_keeps_important_text_in_document_order(structured_html):
    markdown = html_to_markdown(structured_html)
    chunks = ["First paragraph", "## Setup", "3. Connect player", "def run():", "| Setting |", "Last paragraph"]
    positions = [markdown.index(chunk) for chunk in chunks]
    assert positions == sorted(positions)
    assert "&nbsp;" not in markdown and "\xa0" not in markdown


@pytest.mark.parametrize("content", [None, "", " \n ", "<p>&nbsp;</p>", "<!-- empty -->", "<script>noise</script><style>noise</style>"])
def test_empty_or_noise_only_html_is_rejected(content):
    with pytest.raises(CleaningError):
        html_to_markdown(content)


def test_malformed_html_recovers_important_information(malformed_html):
    markdown = html_to_markdown(malformed_html)
    assert "## Recovery" in markdown
    assert "port 443 and save the player configuration" in markdown


def test_single_column_callout_retains_heading_and_list():
    markdown = html_to_markdown("<table><tr><td><h4>Important</h4><ul><li>Keep port 443</li></ul></td></tr></table>")
    assert "#### Important" in markdown
    assert "- Keep port 443" in markdown


def test_headerless_data_table_retains_first_row():
    markdown = html_to_markdown("<table><tr><td>HTTP</td><td>443</td></tr><tr><td>Retry</td><td>3</td></tr></table>")
    assert "| HTTP | 443 |" in markdown
    assert "| Retry | 3 |" in markdown


def test_unsafe_urls_are_not_reactivated_but_code_remains_literal():
    markdown = html_to_markdown('<p><a href="javascript:alert(1)">label</a></p><pre><code>&lt;script&gt;example()&lt;/script&gt;</code></pre>')
    assert "javascript:" not in markdown
    assert "label" in markdown
    assert "<script>example()</script>" in markdown


def test_encoded_html_in_prose_stays_literal_in_markdown():
    markdown = html_to_markdown("<p>Example: &lt;script&gt;test()&lt;/script&gt; and x &gt; 3.</p>")
    assert "<script>" not in markdown
    assert "&lt;script&gt;test()&lt;/script&gt;" in markdown
    assert "x &gt; 3" in markdown


def test_inline_backticks_and_empty_named_anchor_are_preserved():
    markdown = html_to_markdown('<a id="step"></a><p>Use <code>a`b</code> then <a href="#step">return</a>.</p>')
    assert "`` a`b ``" in markdown
    assert '<a id="step"></a>' in markdown
    assert "[return](#step)" in markdown


def test_article_document_includes_all_metadata(record):
    item = record(42, title="Configure [Player]", html="<h2>Setup</h2><p>Use port 443.</p>")
    markdown = render_article(item)
    assert markdown.startswith("# Configure \\[Player\\]\n")
    assert "Article ID: 42\n" in markdown
    assert f"Article URL: {item['url']}\n" in markdown
    assert f"Updated at: {item['updated_at']}\n" in markdown
    assert "## Setup\n" in markdown


@pytest.mark.parametrize("missing", ["id", "title", "url", "updated_at", "html_content"])
def test_missing_article_metadata_is_rejected(record, missing):
    item = record()
    del item[missing]
    with pytest.raises(CleaningError):
        render_article(item)


def test_filename_is_stable_unique_and_safe(record):
    first = article_from_record(record(1, title='Windows: <Setup> / "Player"?'))
    second = article_from_record(record(2, title=first.title))
    assert article_filename(first) == "1-windows-setup-player.md"
    assert article_filename(first) != article_filename(second)
    assert Path(article_filename(first)).name == article_filename(first)


def test_filename_handles_unicode_and_long_titles(record):
    article = article_from_record(record(7, title="Thiết lập " + "長" * 200))
    name = article_filename(article)
    assert name.startswith("7-thiet-lap")
    assert len(name) < 100
