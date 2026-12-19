# Final submission audit — 19/12/2026

## Tổng kết

| Task | Trạng thái | Kết luận |
|---|---|---|
| 1. Assistant / AI Studio evidence | PARTIAL | Bằng chứng API/web/CLI thật đáp ứng 5 bullet và citations; chưa xác minh account-specific AI Studio existing-Store binding hoặc đề gốc đầy đủ |
| 2. Scheduled Daily Job | PASS | Genuine schedule run thành công; không phải workflow_dispatch; report/checkpoint nhất quán |
| 3. Security / deployment | PARTIAL | Local controls/test PASS, HTTPS/auth challenge live PASS; còn HIGH findings, chưa audit authenticated deployment hoặc NSG/Azure internals |

Không tạo Azure resources, không đổi deployment/DNS/NSG/secrets, không gọi Gemini, không chạy ingestion, không ghi checkpoint và không merge.

## 1. Assistant evidence và giới hạn rubric

Không tìm thấy bản đề gốc/PDF/rubric trong repository. Đối chiếu dựa trên yêu cầu được cung cấp trong hội thoại và docs hiện có: exact system prompt, chỉ uploaded docs, tối đa 5 bullet, tối đa 3 Article URL, câu YouTube và screenshots. Không thể chứng nhận hoàn thành mọi mục của đề gốc khi thiếu tài liệu đó.

- [System prompt nguyên văn](../src/assistant/config.py) không thay đổi trong audit.
- [Web screenshot thật](screenshots/youtube-answer-web.png) và [CLI screenshot thật](screenshots/youtube-answer-cli.png) là bằng chứng **lịch sử API**, không phải screenshot Azure mới hoặc AI Studio.
- [JSON của lần web verification thật 18/12](evidence/assistant-web-verification.json): 5 bullet, 2 unique Article URLs, có bước Files/Assets → Apps → YouTube → Name/URL → Save. Hai URL article trả HTTP 200 khi audit; đây không phải bằng chứng native citations cho mọi câu hỏi trong tương lai.
- Screenshot CLI có 5 bullet/1 Article URL; không thấy key/password. Có local username/path trong terminal, không phải credentials.

[Gemini File Search docs](https://ai.google.dev/gemini-api/docs/file-search) xác nhận Interactions native tool được cấu hình bằng Store name. [Google codelab](https://codelabs.developers.google.com/gemini-file-search-for-rag) minh họa SDK/ADK UI, không chứng minh AI Studio Playground tài khoản này có existing-Store selector. Chưa truy cập được phiên AI Studio đã đăng nhập hoặc xác minh UI binding ở tài khoản; **không kết luận tính năng bị cấm trên toàn platform và không tuyên bố AI Studio testing thành công**. Tên miền aistudio.google.com/docs là nơi host tài liệu, không phải bằng chứng một Playground đã kết nối Store.

Manual action: cung cấp đề gốc; kiểm tra System instructions + File Search existing-Store trong UI tài khoản. Nếu có binding thật, reviewer/user có thể chạy đúng câu YouTube và chụp screenshot; không tạo Store/upload/bật Billing. Nếu không có selector/quyền phù hợp, ghi lại giới hạn quan sát được và xin reviewer chấp nhận web/CLI evidence. Không dán Store ID vào prompt rồi coi đó là tool configuration. Screenshot AI Studio và video submission (nếu rubric yêu cầu) chưa có đường dẫn trong repo.

## 2. Genuine schedule và checkpoint

- Workflow `daily-job.yml` state **active**, variable `DAILY_JOB_ENABLED=true`; default main có cron `0 1 * * *`: 01:00 UTC / 08:00 Asia/Ho_Chi_Minh, không phụ thuộc timezone Azure Japan East.
- [Scheduled run 50451855533](https://github.com/phuchau26/cinder-lattice/actions/runs/50451855533), event **schedule**, success, head `08eded2828a9cf6f28d4c837750cf4712d8eb2ce`.
- Run tạo 06:00:25 UTC, report từ 06:00:53 đến 06:04:18 UTC ngày 19/12 (13:00–13:04 Việt Nam): lệch khoảng 5 giờ so với cron. Nguyên nhân delay chưa được xác minh; không cam kết Actions chạy đúng phút.
- Report: discovered 399, added 0, updated 0, skipped 399, failed 0, deferred 0, success true. Download artifact `daily-job-report-50451855533-1` ở run link.
- [Manual recovery 50248899757](https://github.com/phuchau26/cinder-lattice/actions/runs/50248899757) là **workflow_dispatch**, success. Run 50223919545 trước đó workflow_dispatch failure, không che giấu.
- [Evidence summary](evidence/daily-scheduled-run.json). Download Release asset mới nhất ID 900663648 bằng GET, checksum khớp tên asset. 399 sync active records; 399 document names khớp report, không pending sync record. Upload cache 357 entries đều active; 42 bài adopted ban đầu không cần cùng một cache entry cho mỗi bài. Không có pending operation trong cache.
- Checkpoint là snapshot hiện tại nhất quán với report; không khẳng định nó được tạo mới bởi scheduled run (run skipped có thể reuse checkpoint). Không gọi Gemini inventory để tái xác minh ACTIVE hoặc fixture count.
- Lịch nominal tiếp theo 20/12/2026 01:00 UTC / 08:00 Việt Nam; có thể delay. Không trigger workflow để tạo bằng chứng.

## 3. Security, HTTPS và deployment

### Live checks không credentials

- https://cinder-lattice.duckdns.org và `/api/health` trả **401**; Basic Auth challenge bật. Chưa có credentials để xác minh authenticated health/chat, username hay cấu hình bên trong VM.
- HTTP trực tiếp trả **308**, Location HTTPS. TLS handshake mặc định xác thực certificate hostname/chain thành công, TLS 1.3, issuer Let's Encrypt YE2, expiry 19/03/2027. Không dùng `-k`.
- Cổng 80/443 reachable; 22/8000/2019 không reachable từ máy audit trong timeout. Không suy ra NSG toàn cầu hoặc cổng đóng từ mọi mạng; không sửa rule.
- Rate limiting trên Azure **NOT TESTED**: không có credentials/version xác thực và không flood production. Local fixture kiểm chứng HTTP 429/Retry-After, Basic Auth đúng/sai, invalid request không gọi Gemini.
- Tracked tree và textual Git history được quét known secrets từ .env cùng patterns Gemini/GitHub token/private key; không phát hiện. Không thấy tracked SSH key/.env/token DuckDNS. Đây không chứng minh không có bất kỳ unknown secret hay secret ở VM. Không in secrets hoặc thử password guessing.

### Remediation giới hạn scope

Thêm `Dockerfile.caddy` từ upstream pinned 2.11.9, `apk upgrade --no-cache` để cập nhật OS packages có bản sửa; không thay Caddy binary bằng build tự chế và không đổi Daily image/workflow. Compose dùng candidate `optibot-caddy:local`. **Không deploy candidate lên Azure.**

[Full HIGH review](deployment-security-scan.md) liệt kê mọi remaining HIGH theo package/ID, phân biệt runtime image với build stage. Không có false positive được chứng minh; không suppress findings. Debian HIGH không có FixedVersion trong scan; Go HIGH trong compiled Caddy binary cần upstream/review, không thể sửa bằng apk. Không gắn nhãn “build-only” cho compiled Go dependencies.

Security gate vẫn FAIL do HIGH còn lại. Basic Auth/rate limiter/NSG giảm exposure, không xóa CVE. Xác định actual deployed image IDs, credentials và risk acceptance/patching trước khi tuyên bố production ready. Azure hiện hoạt động theo chủ dự án, nhưng audit không chứng nhận production readiness.

## Tests và submission files

Local: 378 pytest PASS; compileall PASS; Vite production build PASS; 7 Vitest PASS; 2 Playwright PASS. Caddy candidate build/Trivy scan và local Compose fixture auth/proxy/API 422/rate-limit 429 PASS. Không dùng production Gemini trong tests.

[README một trang](../README.md), `.env.sample`, `requirements*.txt`, Daily `Dockerfile`, Web `Dockerfile.web`, candidate `Dockerfile.caddy`, `compose.yaml`, module scraper/cleaner/KB/assistant, scripts, tests, screenshots và workflows đều có trong branch. Generated dataset/state không nằm trong Git theo thiết kế; clone mới cần catalog/config hiện có, không tự upload lại.

[Checklist Azure](azure-vm-checklist.md) áp dụng cho triển khai đã phê duyệt sau này, không phải bằng chứng đã chạy trên VM. [CI runs](https://github.com/phuchau26/cinder-lattice/actions/workflows/ci.yml) có kết quả riêng cho mỗi head.

`origin/main=08eded2` merge PR #8 chứa web commit `4967244`, chưa chứa mọi fixes/enterprise layout/deployment controls của branch submission. `chore/azure-vm-deployment-readiness` chứa các thay đổi đó; không tự merge/rebase. Không có open PR tại thời điểm kiểm tra. Reviewer cần đúng branch hoặc PR được user phê duyệt, không chỉ default main.

## Checklist trước nộp

- [x] Public URL và hướng dẫn setup trong README, không hard-code secret.
- [x] Real web/CLI screenshot, JSON answer ≤5 bullet và ≤3 URLs.
- [x] Genuine schedule success + artifact/checkpoint read-only consistency.
- [x] Relevant tests và security scan thực tế; unresolved findings được công khai.
- [ ] Đối chiếu đề gốc đầy đủ; AI Studio screenshot hoặc reviewer chấp nhận alternative.
- [ ] Cung cấp demo credentials cho reviewer qua kênh riêng; không commit plaintext.
- [ ] Xác nhận branch/PR được chấm; phê duyệt merge riêng nếu cần.
- [ ] Review/accept hoặc sửa remaining HIGH; candidate images chưa deploy.
- [ ] Video/demo link nếu rubric yêu cầu; chưa có trong repo.

**Submission: sẵn bằng chứng kỹ thuật phần lớn, còn PARTIAL rubric/security. Không tuyên bố hoàn thành tuyệt đối hoặc production ready.**
