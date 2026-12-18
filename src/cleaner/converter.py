"""Use BeautifulSoup and markdownify, preserving technical content and source URLs."""

from html import escape
import re
import unicodedata
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Comment, NavigableString
from markdownify import MarkdownConverter

from src.scraper import InvalidResponseError
from src.scraper.models import Article

from . import CleaningError

NOISE = (
    "script, style, noscript, nav, footer, form, button, "
    "[role='navigation'], [role='banner'], [role='contentinfo'], "
    ".site-nav, .site-footer, .cookie-banner, .advertisement, .advertisements, "
    ".ad, .ads, .ad-banner, .adsbygoogle, #ads, #advertisement"
)
HEADINGS = [f"h{level}" for level in range(1, 7)]


def article_from_record(record: dict) -> Article:
    """Validate the normalized Article JSON produced by the crawler."""
    if not isinstance(record, dict):
        raise CleaningError("Article JSON must be an object")
    try:
        article = Article.from_api({
            "id": record.get("id"), "title": record.get("title"),
            "html_url": record.get("url"), "updated_at": record.get("updated_at"),
            "body": record.get("html_content"),
        })
    except InvalidResponseError as error:
        raise CleaningError(str(error)) from None
    if any(char in article.url for char in "\r\n"):
        raise CleaningError("Article URL cannot contain newlines")
    return article


def article_filename(article: Article) -> str:
    title = unicodedata.normalize("NFKD", article.title).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:80].rstrip("-") or "article"
    return f"{article.id}-{slug}.md"


def _safe_url(value) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        return urlsplit(value).scheme.lower() in {"", "http", "https", "mailto", "tel", "ftp"}
    except ValueError:
        return False


def prepare_html(html_content: str):
    """Return a new DOM. No mutation of the source Article or staging files."""
    if not isinstance(html_content, str) or not html_content.strip():
        raise CleaningError("HTML content must be a nonempty string")
    soup = BeautifulSoup(html_content, "html.parser")
    root = soup
    if soup.find("html") or soup.find("body"):
        root = soup.select_one(".article-body") or soup.find("article") or soup.find("main") or soup.body or soup
    for tag in list(root.select(NOISE)):
        if tag.parent is not None:
            tag.decompose()
    for comment in root.find_all(string=lambda value: isinstance(value, Comment)):
        comment.extract()
    for text in list(root.find_all(string=True)):
        if not text.find_parent(["pre", "code"]):
            text.replace_with(NavigableString(str(text).replace("\xa0", " ").replace("\ufeff", "").replace("\u200b", "")))

    # Keep video/tutorial destinations instead of dropping iframe-only information.
    for media in list(root.find_all(["iframe", "video", "audio"])):
        sources = [media.get("src"), *[source.get("src") for source in media.find_all("source")]]
        urls = list(dict.fromkeys(value for value in sources if _safe_url(value)))
        replacement = soup.new_tag("div")
        for url in urls:
            paragraph, link = soup.new_tag("p"), soup.new_tag("a", href=url)
            link.string = media.get("title") or "Embedded media"
            paragraph.append(link)
            replacement.append(paragraph)
        media.replace_with(replacement)
    for link in root.find_all("a", href=True):
        if not _safe_url(link["href"]):
            del link["href"]
    for image in list(root.find_all("img")):
        if not _safe_url(image.get("src")):
            image.replace_with(image.get("alt", ""))

    # GFM table cells cannot contain block headings/lists/code. Single-column
    # callout/layout tables with these blocks become ordinary content, in order.
    for table in list(root.find_all("table")):
        rows = table.find_all("tr")
        single_column = rows and all(len(row.find_all(["td", "th"], recursive=False)) == 1 for row in rows)
        if table.get("role") == "presentation" or (
            single_column and not table.find("th") and table.find(HEADINGS + ["ul", "ol", "pre"])
        ):
            for tag in list(table.find_all(["td", "th", "tr", "tbody", "thead", "tfoot"])):
                tag.unwrap()
            table.name = "div"
    for paragraph in list(root.find_all("p")):
        if not paragraph.get_text(strip=True) and not paragraph.find(["img", "a", "code"]):
            paragraph.decompose()
    return root


def _anchor(tag) -> str:
    anchor_id = tag.get("id") or (tag.get("name") if tag.name == "a" else None)
    return f'<a id="{escape(str(anchor_id), quote=True)}"></a>\n' if anchor_id else ""


class _ArticleConverter(MarkdownConverter):
    """Small library adaptations for code fences, table pipes, and fragment targets."""

    def process_text(self, el, parent_tags=None):
        if parent_tags and "_noformat" in parent_tags:
            return str(el)
        # Text such as &lt;script&gt; must remain literal after HTML decoding,
        # rather than becoming executable raw HTML in a Markdown renderer.
        text = super().process_text(el, parent_tags)
        return text.replace("<", "&lt;").replace(">", "&gt;")

    def convert_pre(self, el, text, parent_tags):
        code = el.get_text()
        if not code.strip():
            return ""
        longest = max((len(run) for run in re.findall(r"`+", code)), default=0)
        fence = "`" * max(3, longest + 1)
        language = ""
        for element in [el, *el.find_all("code", limit=1)]:
            for token in element.get("class", []):
                match = re.fullmatch(r"(?:language|lang)-([A-Za-z0-9_+.-]+)", token)
                if match:
                    language = match.group(1)
            candidate = element.get("data-language", "")
            if candidate and re.fullmatch(r"[A-Za-z0-9_+.-]+", candidate):
                language = candidate
        ending = "" if code.endswith("\n") else "\n"
        return f"\n\n{fence}{language}\n{code}{ending}{fence}\n\n"

    def convert_td(self, el, text, parent_tags):
        return super().convert_td(el, re.sub(r"(?<!\\)\|", r"\|", text), parent_tags)

    convert_th = convert_td

    def convert_hN(self, n, el, text, parent_tags):
        return "\n\n" + _anchor(el) + super().convert_hN(n, el, text, parent_tags)

    def convert_a(self, el, text, parent_tags):
        if "_noformat" in parent_tags:
            return text
        return _anchor(el) + super().convert_a(el, text, parent_tags)


def html_to_markdown(html_content: str) -> str:
    root = prepare_html(html_content)
    if not root.get_text(strip=True) and not root.find("img"):
        raise CleaningError("HTML has no article content after removing non-article elements")
    converter = _ArticleConverter(
        heading_style="ATX", bullets="-", wrap=False, autolinks=False,
        newline_style="BACKSLASH", table_infer_header=False,
        keep_inline_images_in=["td", "th", *HEADINGS],
    )
    markdown = converter.convert_soup(root).strip("\n")
    if not markdown.strip():
        raise CleaningError("HTML conversion produced empty Markdown")
    return markdown + "\n"


def render_article(record: dict) -> str:
    article = article_from_record(record)
    title = re.sub(r"([\\`*_{}\[\]<>#!|])", r"\\\1", " ".join(article.title.split()))
    return (
        f"# {title}\n\nArticle ID: {article.id}\nArticle URL: {article.url}\n"
        f"Updated at: {article.updated_at}\n\n---\n\n{html_to_markdown(article.html_content)}"
    )
