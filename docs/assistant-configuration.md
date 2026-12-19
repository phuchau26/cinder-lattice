# OptiBot Assistant configuration

`src/assistant/config.py` giữ nguyên system prompt của đề; `service.py` tái sử dụng
`query_store()` và `resolve_citations()`. Mỗi request gửi `system_instruction`
riêng với File Search tool và Store hiện có; không tạo một Assistant resource
riêng trên Gemini. Model lấy từ `GEMINI_MODEL`, mặc định `gemini-3.5-flash-lite`.

Milestone hiện tại: đã nạp **42 bài OptiSigns thật và 1 fixture test**, tổng
43 document ACTIVE ở lần kiểm chứng API trước. Tài liệu/screenshot được cập nhật
offline; không gọi lại Gemini để xác nhận inventory trong lần cập nhật này.

```text
You are OptiBot, the customer-support bot for OptiSigns.com.

• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply.
```

## Nguồn và giới hạn kiểm tra

`--catalog` là ingestion report, không phải Cleaner manifest. CLI nhận nhiều
catalog để ánh xạ cả 30 bài gốc và 12 bài bổ sung. Chỉ nhận record ACTIVE, đúng
Store, đúng SHA-256 display name và HTTPS Article URL trên support.optisigns.com
với Article ID tương ứng. Catalog là bằng chứng local của lần ingestion, không
phải live inventory; phải giữ catalog đáng tin và cập nhật khi corpus thay đổi.

Không có native citation hoặc có citation không xác định (kể cả fixture không
nằm trong catalog bài thật): trả lời từ chối. Các source hợp lệ được dedup và
hiển thị tối đa ba dòng `Article URL:`. Nếu model vượt năm bullet, đưa URL sai,
trùng hoặc sai định dạng, trả link tài liệu thay vì cắt mất bước hướng dẫn.
Native citations đầy đủ và raw answer chỉ có trong diagnostics `--json`;
`answer` là phần đã kiểm tra để hiển thị. Nguồn hợp lệ không chứng minh mọi claim
đều được nguồn hỗ trợ; prompt injection, nội dung ngoài phạm vi nhưng vô tình có
citation và lỗi ngữ nghĩa vẫn cần kiểm thử/review. System prompt không bảo đảm
chống bịa tuyệt đối. Không có history/multi-turn hoặc frontend trong bước này.

## Chạy và tự chụp screenshot

Từ thư mục gốc, kích hoạt venv đã có và giữ nguyên `.env`. Nếu chưa cài
dependencies, chạy `python -m pip install -r requirements.txt`. Dùng `.env.sample`
làm mẫu chỉ khi chưa có `.env`; cấu hình `GEMINI_API_KEY`,
`GEMINI_MODEL=gemini-3.5-flash-lite` và `GEMINI_FILE_SEARCH_STORE_NAME` của Store
hiện có. Assistant không tạo Store khi thiếu cấu hình; biến trong terminal ưu
tiên hơn `.env`.

```powershell
.\.venv\Scripts\Activate.ps1
python -m scripts.ask_assistant --show-prompt
$base = 'data/knowledge_base/ingestion-rerun.json'
$extra = 'data/knowledge_base/supplemental-12-20261218T014035Z-d5b461be/rerun.json'
python -m scripts.ask_assistant --catalog $base --catalog $extra --question 'How do I add a YouTube video?'
python -m scripts.ask_assistant --catalog $base --catalog $extra --question 'What is the best recipe for chocolate cake?'
```

1. Chụp prompt từ lệnh `--show-prompt` (offline).
2. Chạy câu YouTube và chụp câu hỏi, tối đa năm bullet, dòng Article URL.
3. Mở URL bài YouTube trong browser và đối chiếu Files/Assets → Apps → YouTube,
   Name/URL → Save → assign screen/playlist; chụp bài nguồn nếu cần.
4. Chụp câu hỏi ngoài phạm vi và lời từ chối.
5. Khi cần kiểm tra citation, thêm `--json`. Chỉ dùng trường `answer` làm reply;
   xem `citations[].article_id`, `article_url`, `resolution` và
   `source_contains_article_url` để kiểm tra provenance. Một chunk không chứa
   metadata URL vẫn có thể ánh xạ đúng qua file identity.
6. Không chụp `.env`, API Keys page hoặc terminal đang hiển thị credentials.
   Mỗi câu hỏi là một API request thật; gặp quota thì dừng, không bật Billing.

Các đường dẫn dataset/catalog trên là artifact local bị Git ignore; clone repo
mới không tự có corpus hoặc các report này. CLI báo lỗi trước request nếu
catalog thiếu/sai, không tự upload lại dữ liệu.

## Screenshot YouTube đã lưu

![Câu hỏi YouTube, câu trả lời và Article URL trong Python CLI](screenshots/youtube-answer-cli.png)

Ảnh gốc `docs/screenshots/youtube-answer-cli.png` được giữ nguyên. Đây là kết quả
**Python CLI dùng Gemini File Search API trong terminal VS Code, không phải
Google AI Studio Playground**. Ảnh thể hiện lệnh `python -m scripts.ask_assistant`,
câu hỏi “How do I add a YouTube video?”, năm bullet trả lời và một dòng
`Article URL:` trỏ đến [bài YouTube chính thức](https://support.optisigns.com/hc/en-us/articles/360051014713-How-to-Use-YouTube-with-OptiSigns).
Các bước Files/Assets → Apps → YouTube → Name/URL → Save và assign phù hợp nguồn.

Đã kiểm tra trực quan: không hiển thị API key hoặc nội dung `.env`; tên tab
`.env` có xuất hiện nhưng file không mở nội dung. Có tên user/host và đường dẫn
workspace local trong terminal. PNG không có text/EXIF metadata. Ảnh không hiển
thị native annotation hoặc inventory Store; phần đó thuộc báo cáo kiểm thử API
trước. Không suy ra từ riêng ảnh rằng toàn bộ corpus đã được kiểm tra hoặc rằng
Assistant không thể trả lời sai.

## Google AI Studio: điều đã xác minh và điều chưa xác minh

Đối chiếu tài liệu chính thức ngày 18/12/2026:

- [File Search](https://ai.google.dev/gemini-api/docs/file-search) mô tả
  `file_search_store_names` trong Interactions và native file citations.
- [Interactions API](https://ai.google.dev/api/interactions-api) có trường
  `system_instruction`. Integration thực tế của repo đã kiểm chứng cả hai.
- [AI Studio updates](https://blog.google/innovation-and-ai/technology/developers-tools/ai-studio-updates-more-control/)
  xác nhận saved system instructions trong AI Studio. Điều này không chứng minh
  Playground tự thấy các File Search Store đã tạo qua API.
- [File Search announcement](https://blog.google/innovation-and-ai/technology/developers-tools/file-search-gemini-api/)
  có demo AI Studio nhưng ghi cần paid API key. Không dùng demo này để vượt
  constraint Free Tier; không bật Billing.

Không xác minh được UI tài khoản hiện tại: browser access host và native pipe
của phiên làm việc không khả dụng. Chưa cấu hình/lưu prompt trong AI Studio;
chưa xác nhận có Store picker hay khả năng chọn Store hiện tại. Không kết luận
rằng mọi UI AI Studio đều hỗ trợ, hoặc đều không hỗ trợ tính năng đó.

Để tự kiểm tra UI mà không upload lại:

1. Mở [Google AI Studio](https://aistudio.google.com/), đăng nhập và mở Playground
   cho Gemini, chọn model tương ứng nếu tài khoản cung cấp.
2. Tìm mục System instructions theo giao diện hiện tại, dán nguyên prompt ở trên.
   Chụp cấu hình này; đừng nhầm instructions của coding agent trong Build mode
   với instructions gửi cho OptiBot.
3. Kiểm tra tool settings có File Search và lựa chọn **existing Store** không.
   Chỉ chọn Store ID đang cấu hình trong `.env` nếu lựa chọn ấy thực sự tồn tại.
   Không nhập API key vào chat, không bấm tạo Store/upload/bật Billing.
4. Chỉ khi UI đã gắn đúng Store, hỏi câu YouTube, kiểm tra câu trả lời/citation
   rồi chụp. Dán Store ID vào user prompt không phải cấu hình File Search tool.
5. Nếu không có lựa chọn hoặc UI yêu cầu paid key: ghi rõ screenshot UI RAG chưa
   đáp ứng. Dùng screenshot CLI/API + exact prompt + native citations làm bằng
   chứng kỹ thuật thay thế và giải thích giới hạn cho reviewer; cần reviewer
   chấp nhận nếu đề bắt buộc screenshot Playground. Không gọi đó là screenshot
   Assistant đã kết nối Store trong AI Studio.

## Kiểm thử

```powershell
python -m pytest
python -m compileall -q main.py src scripts tests
```

Offline tests mock Gemini và chặn mạng. Live verification local:
`data/knowledge_base/assistant-20261218T015631Z/verification.json` (ignored).
YouTube: năm bullet, một Article URL, native citations về Article 360051014713;
đối chiếu nội dung với Markdown nguồn đạt. Ngoài phạm vi (chocolate cake): model
tự từ chối và service trả lời từ chối không có URL. Store inventory trước/sau
giống hệt: 43 ACTIVE, giữ cả fixture. Hai tình huống này không chứng minh mọi
câu ngoài phạm vi hoặc prompt injection đều bị chặn.

Milestone còn thiếu: chưa xác nhận Playground có thể dùng Store hiện tại, chưa
có screenshot RAG trong Playground. [Daily Job](daily-job.md) đã có pipeline và
Docker one-shot, và đã có scheduled run thành công ngày 19/12/2026; xem [final audit](final-submission-audit.md). Assistant
có thể dùng catalog mới tại `data/daily/assistant-catalog.json` sau mỗi job, thay
cho catalog ingestion cũ khi document đã được cập nhật. Screenshot CLI là bằng chứng API, không
tự động thay thế yêu cầu screenshot AI Studio của đề.
