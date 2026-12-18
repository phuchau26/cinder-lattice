# OptiBot Mini-Clone — cinder-lattice

Backend Python cho OptiSigns Fullstack Take-Home Test: Help Center → HTML/Markdown → Gemini File Search → OptiBot Assistant.

**Trạng thái:** đã nạp **42 bài OptiSigns thật + 1 fixture test**, indexing ACTIVE; upload có SHA-256 dedup và checkpoint. Assistant dùng system prompt nguyên văn của đề, tối đa 5 bullet và 3 dòng Article URL không trùng; thiếu nguồn thì từ chối, vượt định dạng thì trả link tài liệu. Citation hợp lệ không bảo đảm mọi claim đúng hoặc chống hallucination tuyệt đối.

**Kiến trúc:** `src/scraper/` fetch public Zendesk; `src/cleaner/` chuyển HTML bằng BeautifulSoup4/markdownify; `src/knowledge_base/` quản lý Store, upload/indexing/query; `src/assistant/` cấu hình và kiểm tra reply. Gemini quản lý embedding `models/gemini-embedding-2`, chunking 200 tokens/overlap 20; không tự dựng vector database. `main.py` vẫn là skeleton.

**Cấu hình** — Python 3.12, tại gốc repository:

```powershell
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.sample .env }
python -m scripts.ask_assistant --show-prompt  # Offline
```

Trong `.env`, cấu hình `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite` và `GEMINI_FILE_SEARCH_STORE_NAME` của Store hiện có; không để trống Store khi chạy Assistant. Environment của terminal ưu tiên hơn `.env`. Giữ secrets ngoài Git; không bật Billing.

**Chạy Assistant:** làm theo [lệnh chạy đầy đủ](docs/assistant-configuration.md#chạy-và-tự-chụp-screenshot), dùng hai ingestion report của bộ 30 + 12 bài qua `--catalog`, rồi truyền `--question`. `--json` cung cấp native citations để kiểm tra provenance. Câu hỏi gọi Gemini thật; catalog và dataset là artifact local được ignore, không có sẵn khi clone repo. [Quy trình ingestion](docs/knowledge-base-ingestion.md).

**Bằng chứng:** [screenshot YouTube](docs/screenshots/youtube-answer-cli.png) hiển thị câu hỏi, 5 bullet và URL [bài nguồn](https://support.optisigns.com/hc/en-us/articles/360051014713-How-to-Use-YouTube-with-OptiSigns). Đây là **Python CLI dùng Gemini File Search API, không phải AI Studio Playground**. Câu hỏi ngoài phạm vi (chocolate cake) đã được kiểm thử và bị từ chối.

**Kiểm thử offline / CI:** mock HTTP/Gemini, chặn mạng; CI chạy Python 3.12, không cần secrets.

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
python -m compileall -q main.py src scripts tests
```

**Chưa hoàn thiện:** chưa xác nhận Playground dùng được Store hiện có hoặc có screenshot RAG trong Playground; Daily Job và deployment chưa hoàn thiện, Docker hiện chỉ chạy skeleton. Chưa có frontend/multi-turn. Chỉ crawl public `en-us`; Cleaner chưa kiểm chứng merged cells và còn một ảnh không alt bị bỏ trong bài Upload/Manage Assets. Xem [giới hạn và cách kiểm tra AI Studio](docs/assistant-configuration.md#google-ai-studio-điều-đã-xác-minh-và-điều-chưa-xác-minh). Screenshot CLI không được coi là đã đáp ứng yêu cầu AI Studio nếu reviewer chưa chấp nhận.
