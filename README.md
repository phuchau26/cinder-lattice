# OptiBot Mini-Clone — cinder-lattice

Backend Python cho OptiSigns Fullstack Take-Home Test: Help Center → HTML/Markdown → Gemini File Search → OptiBot Assistant.

**Trạng thái:** đã nạp **42 bài OptiSigns thật + 1 fixture test**, indexing ACTIVE; upload có SHA-256 dedup và checkpoint. Assistant giữ prompt của đề, tối đa 5 bullet/3 Article URL; không bảo đảm chống hallucination tuyệt đối.

**Kiến trúc:** `src/scraper/` fetch public Zendesk; `src/cleaner/` chuyển HTML bằng BeautifulSoup4/markdownify; `src/knowledge_base/` quản lý Store, upload/indexing/query; `src/assistant/` cấu hình và kiểm tra reply. `main.py` điều phối Daily Job một lần rồi thoát.

**Cấu hình** — Python 3.12, tại gốc repository:

```powershell
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.sample .env }
python -m scripts.ask_assistant --show-prompt  # Offline
```

Trong `.env`, cấu hình `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite` và `GEMINI_FILE_SEARCH_STORE_NAME` của Store hiện có; không để trống Store khi chạy Assistant. Daily Job hỗ trợ `API_KEY` khi `GEMINI_API_KEY` trống. Environment của terminal ưu tiên hơn `.env`; không commit secrets hoặc bật Billing.

**Assistant:** [lệnh chạy và cấu hình](docs/assistant-configuration.md#chạy-và-tự-chụp-screenshot); dùng `data/daily/assistant-catalog.json` sau Daily Job. Câu hỏi gọi API thật. Dataset/catalog bị ignore, không có sẵn khi clone. [Ingestion](docs/knowledge-base-ingestion.md).

**Bằng chứng:** [screenshot YouTube](docs/screenshots/youtube-answer-cli.png) hiển thị câu hỏi, 5 bullet và URL [bài nguồn](https://support.optisigns.com/hc/en-us/articles/360051014713-How-to-Use-YouTube-with-OptiSigns). Đây là **Python CLI dùng Gemini File Search API, không phải AI Studio Playground**.

**Kiểm thử offline / CI:** mock HTTP/Gemini, chặn mạng; CI chạy Python 3.12, không cần secrets.

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
python -m compileall -q main.py src scripts tests
```

**Daily Job:** [hướng dẫn local/Docker, bootstrap và GitHub Secrets](docs/daily-job.md). `python main.py` discovery public `en-us` qua pagination → SHA-256 change detection → Cleaner → upload/indexing → cleanup → JSON report. Cần bootstrap state trước; lệnh này gọi API thật. [Workflow](.github/workflows/daily-job.yml) đặt **08:00 Asia/Ho_Chi_Minh** (01:00 UTC), có manual dispatch; state lưu bền qua Release assets, report qua [Actions logs/artifacts](https://github.com/phuchau26/cinder-lattice/actions). Chưa kích hoạt lịch cloud: cần đưa workflow lên default branch, publish bootstrap, cấu hình secrets và bật biến `DAILY_JOB_ENABLED`.

**Chưa hoàn thiện:** chưa xác nhận Playground dùng được Store hiện có hoặc có screenshot RAG trong Playground; Daily Job chưa chạy live/deploy lịch trên cloud. Xem [giới hạn AI Studio](docs/assistant-configuration.md#google-ai-studio-điều-đã-xác-minh-và-điều-chưa-xác-minh); screenshot CLI chưa được coi là đáp ứng yêu cầu Playground.
