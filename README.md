# OptiBot Mini-Clone

Backend Python cho OptiSigns Fullstack Take-Home Test: Gemini File Search và discovery/fetching raw HTML từ Help Center công khai.

**Kiến trúc:** `src/scraper/` có HTTP client, Article model, discovery và fetcher. `src/knowledge_base/` quản lý store, upload/index và query/citations. `scripts/` chứa các smoke tests; `tests/unit/` chứa pytest tests. Cleaner, assistant và `main.py` vẫn là skeleton; `data/articles/` dành cho Markdown tương lai.

**Cấu hình và chạy** — Python 3.12, terminal tại gốc repository:

```powershell
python -m pip install -r requirements.txt
# Chỉ sao chép khi chưa có .env; giữ nguyên file hiện tại nếu đã có:
if (-not (Test-Path .env)) { Copy-Item .env.sample .env }
```

Gemini: tự điền `GEMINI_API_KEY`, đặt `GEMINI_MODEL=gemini-3.5-flash-lite`; để trống `GEMINI_FILE_SEARCH_STORE_NAME` lần đầu để test lưu ID. Biến môi trường terminal được ưu tiên hơn `.env`. Không commit `.env`; mẫu duy nhất là `.env.sample`. Crawler không cần credentials, không đọc `.env` hoặc gọi Gemini.

```powershell
python main.py                                      # Chỉ thông báo skeleton
python scripts/test_gemini_connection.py             # API thật, kiểm tra kết nối
python -m scripts.test_file_search --timeout 180     # API thật, kiểm tra retrieval
python -m scripts.crawl_help_center --limit 3 --page-size 1  # Public Zendesk API
```

**Crawler:** dùng `https://support.optisigns.com/api/v2/help_center/en-us/articles.json` và `/articles/{id}.json`. Hỗ trợ cursor/offset pagination, dedup ID/URL, timeout/retry, HTTP 429 `Retry-After` và 404/410. Kiểm tra metadata, ID/URL và readable HTML; HTTP 200 không đủ. Lần chạy thật đã xác minh 3/3 bài qua 3 trang cursor. Raw API JSON, Article JSON và manifest lưu riêng từng run trong `data/staging/help_center/` (Git ignored). CLI giới hạn 3 bài; chưa mở rộng 30+ hoặc dùng HTML fallback. [Zendesk API](https://developer.zendesk.com/api-reference/help_center/help-center-api/articles/).

**File Search:** create/reuse store → SHA-256 chống trùng → upload Markdown → poll indexing → ACTIVE → Interactions + native File Search → answer/citations. Fixture là dữ liệu giả lập, có `Article URL:` example; integration đã PASS và skip upload trùng khi chạy lại. Crawler chưa nối với luồng này.

**Embedding/chunking:** Gemini quản lý `models/gemini-embedding-2`, không có vector database riêng. Chunk tối đa 200 tokens, overlap 20; API không cung cấp số chunk thực tế nên không báo số lượng ước đoán. Model trả lời đọc từ `GEMINI_MODEL`.

**Kiểm thử offline và CI** — không cần API key, không gọi mạng hoặc đọc `.env` thật:

```powershell
python -m pip install -r requirements-dev.txt
python -m compileall -q main.py src scripts tests
python -m pytest
```

Unit tests mock HTTP/Gemini và chặn mạng. GitHub Actions chạy compileall/pytest trên Python 3.12 khi push branch hoặc cập nhật PR vào `main`; không chạy live crawler/integration hoặc dùng Gemini secrets. Không tự bật Billing.

**Giới hạn:** raw HTML được giữ nguyên, chưa sạch/an toàn để render trực tiếp. Chưa có Markdown cleaner, crawler→Gemini upload, cập nhật/xóa bài, frontend hay daily job. Crawler chỉ thấy bài public `en-us`, chưa đếm toàn bộ site; preview bỏ script/style chỉ để kiểm tra, không sửa HTML. File Search state/lock được ignore, lock chỉ bảo vệ một workspace; timeout không phải deadline toàn bộ request. Docker chỉ chạy skeleton, chưa kiểm thử build.

Tài liệu: [Gemini File Search](https://ai.google.dev/gemini-api/docs/file-search).
