# OptiBot Mini-Clone

Backend Python cho OptiSigns Fullstack Take-Home Test: crawl Help Center, làm sạch Markdown và kiểm chứng Gemini File Search riêng biệt.

**Kiến trúc:** `src/scraper/` quản lý HTTP, discovery/fetching và Article model. `src/cleaner/` chuyển HTML và xử lý manifest. `src/knowledge_base/` quản lý store, indexing và query/citations. `src/assistant/` giữ prompt nguyên văn và kiểm tra nguồn/định dạng; [hướng dẫn Assistant và screenshot](docs/assistant-configuration.md). `main.py` vẫn là skeleton.

**Cấu hình và chạy** — Python 3.12, terminal tại gốc repository:

```powershell
python -m pip install -r requirements.txt
# Chỉ sao chép khi chưa có .env; giữ nguyên file hiện tại nếu đã có:
if (-not (Test-Path .env)) { Copy-Item .env.sample .env }
```

Gemini: điền `GEMINI_API_KEY`, đặt `GEMINI_MODEL=gemini-3.5-flash-lite`; để trống `GEMINI_FILE_SEARCH_STORE_NAME` lần đầu. Terminal environment được ưu tiên hơn `.env`; không commit secrets. Crawler không cần credentials; Cleaner chỉ đọc local, không gọi Zendesk/Gemini.

```powershell
python main.py                                      # Chỉ thông báo skeleton
python scripts/test_gemini_connection.py             # API thật, kiểm tra kết nối
python -m scripts.test_file_search --timeout 180     # API thật, kiểm tra retrieval
python -m scripts.crawl_help_center --limit 3 --page-size 1  # Public Zendesk API
python -m scripts.clean_articles --input-dir data/staging/help_center/20261217T155820Z-915e967f
```

**Crawler:** public [Zendesk API](https://developer.zendesk.com/api-reference/help_center/help-center-api/articles/) tại `support.optisigns.com`, `/api/v2/help_center/en-us/articles.json` và `/articles/{id}.json`. Có pagination, dedup, retry/429 và xử lý bài mất. Đã fetch 30 bài; CLI tối đa 30. Raw JSON/manifest lưu tại `data/staging/help_center/`, được ignore; chưa dùng HTML fallback.

**Cleaner:** dùng BeautifulSoup4 và markdownify; giữ metadata, H1–H6, relative links, lists, code và tables. Bỏ script/style/navigation/ads/footer; hộp một cột có block content chuyển thành đoạn có cấu trúc, video thành link. Output `data/processed/articles/{id}-{slug}.md`, có manifest mỗi run trong `manifests/`. Rerun tái sử dụng file giống hệt; file khác nội dung được giữ và báo conflict. Không xóa raw/output cũ; processed data được ignore. Dataset local phải có `manifest.json` và `articles/{id}.json`.

**File Search:** fixture có create/reuse store; [batch ingestion](docs/knowledge-base-ingestion.md) chỉ dùng Store đã cấu hình, đọc manifest Markdown → SHA-256 dedup → resumable indexing → ACTIVE → query/citations. Corpus local đã bổ sung 12 bài, tổng 42 bài thật + 1 fixture, gồm hướng dẫn YouTube. Assistant chỉ đọc Store, ánh xạ native citation qua ingestion report về Article URL; thiếu nguồn thì từ chối, quá 5 bullet thì trả link. Đây không phải bảo đảm chống hallucination tuyệt đối.

**Embedding/chunking:** Gemini quản lý `models/gemini-embedding-2`; tối đa 200 tokens/chunk, overlap 20. Không tự dựng vector database hoặc báo số chunk thực tế khi API không cung cấp.

**Kiểm thử offline và CI** — không cần API key, không gọi mạng hoặc đọc `.env` thật:

```powershell
python -m pip install -r requirements-dev.txt
python -m compileall -q main.py src scripts tests
python -m pytest
```

Unit tests mock HTTP/Gemini và chặn mạng. GitHub Actions chạy compileall/pytest trên Python 3.12 khi push branch hoặc cập nhật PR vào `main`; không chạy live crawler/integration hoặc dùng Gemini secrets. Không tự bật Billing.

**Giới hạn:** chỉ crawl public `en-us`. Cleaner giữ named anchors để fragment links hoạt động; không tải media và chưa kiểm chứng tables có merged cells. Không tự thay thế Markdown đã sửa. Chưa có frontend/daily job; Docker chỉ chạy skeleton. File Search state/lock được ignore; lock chỉ bảo vệ một workspace.

Tài liệu: [Gemini File Search](https://ai.google.dev/gemini-api/docs/file-search).
