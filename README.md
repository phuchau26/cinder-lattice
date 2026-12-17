# OptiBot Mini-Clone

Backend Python cho OptiSigns Fullstack Take-Home Test; hiện kiểm chứng Gemini File Search bằng fixture giả lập, chưa crawl bài thật.

**Kiến trúc:** `src/knowledge_base/store_manager.py` quản lý store; `uploader.py` upload/index; `query.py` hỏi đáp và citations. `scripts/` chứa test kết nối và integration; `tests/unit/` chứa pytest tests, `tests/fixtures/` chứa dữ liệu giả lập. `data/articles/` dành cho Markdown tương lai. Scraper, cleaner, assistant và `main.py` vẫn là skeleton.

**Cấu hình và chạy** — Python 3.12, terminal tại gốc repository:

```powershell
python -m pip install -r requirements.txt
# Chỉ sao chép khi chưa có .env; giữ nguyên file hiện tại nếu đã có:
if (-not (Test-Path .env)) { Copy-Item .env.sample .env }
```

Tự thay placeholder `GEMINI_API_KEY` bằng key riêng và đặt `GEMINI_MODEL=gemini-3.5-flash-lite`. Để trống `GEMINI_FILE_SEARCH_STORE_NAME` lúc đầu; test lưu ID để tái sử dụng, không sửa key. Biến môi trường terminal được ưu tiên hơn `.env`. Không commit `.env`; `.env.sample` là mẫu cấu hình duy nhất.

```powershell
python main.py                                      # Chỉ thông báo skeleton
python scripts/test_gemini_connection.py             # API thật, kiểm tra kết nối
python -m scripts.test_file_search --timeout 180     # API thật, kiểm tra retrieval
```

**Luồng File Search:** create/reuse store → SHA-256 chống trùng → upload Markdown → poll operation → chờ document ACTIVE → Interactions API + native File Search → answer và file citations. Test yêu cầu đúng mã duy nhất trong fixture và có citation; fixture ghi rõ dữ liệu giả lập, có `Article URL:` example.

**Embedding/chunking:** Gemini quản lý `models/gemini-embedding-2`, không có vector database riêng. Chunk tối đa 200 tokens, overlap 20; API không cung cấp số chunk thực tế nên không báo số lượng ước đoán. Model trả lời đọc từ `GEMINI_MODEL`.

**Kiểm thử offline và CI** — không cần API key, không gọi mạng hoặc đọc `.env` thật:

```powershell
python -m pip install -r requirements-dev.txt
python -m compileall -q main.py src scripts tests
python -m pytest
```

Unit tests bao phủ store, bảo toàn cấu hình, upload/chống trùng, polling/timeout/resume, citations và lock. GitHub Actions (`.github/workflows/ci.yml`) chạy compileall và pytest trên Python 3.12 khi push branch hoặc cập nhật PR vào `main`; không chạy integration hay dùng Gemini secrets. Integration đã PASS với một fixture và skip upload khi chạy lại. Không tự bật Billing; quota/quyền truy cập phụ thuộc project Free Tier.

**Giới hạn:** state operation lưu trong `data/.file_search_state.json`; lock/state/log/cache được Git ignore. Sau timeout, chạy lại để tiếp tục. Upload chưa rõ kết quả bị chặn retry mù: kiểm tra store/state trước khi xử lý thủ công. Lock chỉ bảo vệ một workspace; sau crash chỉ xóa lock khi tiến trình cũ đã dừng. Timeout polling không phải giới hạn toàn bộ thời gian request. Chưa có crawler, cập nhật/xóa bài cũ, frontend hoặc daily job; Docker hiện chỉ chạy skeleton và chưa kiểm thử build.

Tài liệu: [Gemini File Search](https://ai.google.dev/gemini-api/docs/file-search).
