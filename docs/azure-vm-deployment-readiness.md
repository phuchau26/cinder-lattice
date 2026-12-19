# Audit khả năng triển khai Azure VM

## Kết luận: NOT READY để public deploy ngay

Container stack đã build và smoke test thành công trên Linux Engine của Docker Desktop ở Windows. Chưa tạo Azure resource, chưa chạy trên Ubuntu 24.04/VM 1 vCPU 2 GiB, chưa kiểm chứng DNS/TLS public hoặc tải Gemini thật. Đã bổ sung limiter và Basic Auth tùy chọn; cần bật Basic Auth, HTTPS và giới hạn NSG trước public demo. Scan còn HIGH vulnerabilities, xem cập nhật bên dưới. Không migration Daily Job trong milestone này.

Branch gốc: `feat/chat-web-interface` tại `989bc18`; branch audit: `chore/azure-vm-deployment-readiness`. Không sửa business logic, system prompt, Store hoặc GitHub Actions scheduler. Không xác nhận lại con số 399 bằng API trong audit này.

**Cập nhật 19/12/2026:** [Checklist VM từng bước](azure-vm-checklist.md) · [Security scan](deployment-security-scan.md). Những số đo/image 2.11.2 bên dưới là snapshot audit ban đầu; Compose hiện pin Caddy 2.11.9.

## Checklist kiểm chứng

| Hạng mục | Kết quả | Bằng chứng / giới hạn |
|---|---|---|
| Compose parse | PASS | `docker compose config --quiet`, cả cấu hình mặc định và fixture |
| Web multi-stage build | PASS | Node build → Python wheels → Python runtime, không Vite server |
| Daily image build | PASS | Giữ nguyên Dockerfile và CMD `python main.py` |
| Caddy image pull/config | PASS | `caddy:2.11.2-alpine`, validate HTTP config |
| Frontend production qua proxy | PASS | GET `/` có root HTML, static bundle được build |
| Backend health qua proxy | PASS | GET `/api/health` = 200; không chứng minh Gemini/key hợp lệ |
| API routing | PASS | 422 cho câu rỗng qua Caddy; chat 200/citations bằng mock trong image, network none |
| Request size limit | PASS | 17,000 byte trả 413, giới hạn Caddy 16KB |
| Web non-root/image exclusions | PASS | UID 10001; không `.env`, `.git`, Node runtime, node_modules hoặc daily data |
| Daily non-root qua Compose | PASS | UID 1000; writable audit report bind mount |
| Image build không dùng real key | PASS | Không build ARG/env credentials; context allowlist, fixture khi chạy |
| Health/restart/graceful shutdown | PASS / NOT TESTED | Web healthy; recreate/start OK; SIGTERM có Application shutdown complete, exit 143, OOM=false. Chưa reboot host hoặc thử request đang chờ Gemini khi shutdown |
| Persistent Caddy volumes | PASS | Probe `/data` và `/config` còn sau force-recreate; probe đã dọn |
| Persistent Daily reports | PASS | Startup thiếu key exit 1; report đọc được từ container mới, chỉ audit directory |
| Incremental/recovery | PASS (offline) | Existing Docker mock smoke: added/skipped/updated/cleanup/failure; pytest gồm resume/checkpoint. Không chạy live |
| Checkpoint/staging bind | PASS cấu hình / NOT TESTED production | Toàn `/app/data` mount vào `data/vm`; không restore hoặc sửa checkpoint production |
| Frontend regressions | PASS | Build, 7 Vitest, 2 Playwright desktop/mobile |
| Python regressions | PASS | 378 pytest; compileall |
| Resource limits | PASS cấu hình | Web 512MiB/0.75 CPU, Caddy 128MiB/0.25 CPU, Daily profile 512MiB/0.5 CPU |
| Log rotation | PASS cấu hình / NOT TESTED rotation thực tế | json-file 10m × 3 mỗi service; không tạo 30MB log giả |
| HTTPS public/certificate renewal | NOT TESTED | Cần domain/DNS/NSG; HTTP audit không cấp certificate |
| Azure VM 1vCPU/2GiB/32GiB | NOT TESTED | Không provision; số đo local không đại diện tải thật trên VM |
| Security vulnerability scan | PASS thực thi / FAIL security gate | Trivy scan cả 3 images, còn HIGH; xem deployment-security-scan.md |
| CI cho branch audit | NOT TESTED | Không đổi workflow; test container mới hiện chạy local |

## Phát hiện, nguyên nhân và sửa đổi

| Mức độ | Phát hiện | Xử lý |
|---|---|---|
| Cao | Dockerfile hiện tại chỉ chạy Daily Job, thiếu frontend/FastAPI runtime và reverse proxy | Thêm `Dockerfile.web`, `compose.yaml`, `deploy/Caddyfile`; giữ Daily Dockerfile cũ |
| Cao | Chưa có volume, log rotation hoặc giới hạn tài nguyên cho VM | Bind catalog read-only; persist toàn Daily data; named volumes Caddy; memory/CPU/pids/log limits |
| Cao | Dùng catalog sai hoặc thiếu có thể làm startup fail/refuse citations | Web fail-fast bằng validator hiện có; bắt buộc chuyển catalog đã xác thực tới VM, không bootstrap/upload lại |
| Cao, còn lại | Public unauthenticated chat có thể tiêu thụ Gemini quota | Default chỉ bind loopback; NSG allowlist reviewer/admin IP trước demo. Không coi body/concurrency limits là authentication hoặc per-user rate limit |
| Cao, còn lại | Chạy đồng thời VM Daily và Actions trên cùng Store có thể xung đột | Profile Daily tắt mặc định; backend GitHub Release giữ remote lock. Chưa cài Cron hoặc chuyển scheduler |
| Trung bình | Python dependencies chưa có lock đầy đủ; base tags có thể đổi theo thời gian | Giữ dependencies để tránh thay SDK ngoài scope; ghi nhận cần pin/digest và scan trước production dài hạn |
| Trung bình | Daily Dockerfile mặc định root do CI bind mounts hiện hữu | Không đổi image mặc định gây regression CI; Compose dùng UID/GID host. Cần `install -d` và đúng ownership trên Ubuntu |
| Trung bình | Caddy official image chạy root | Capabilities chỉ NET_BIND_SERVICE, no-new-privileges; chỉ expose 80/443, không expose admin API |
| Trung bình | Named volumes và JSON reports không có retention tự động | Log container đã rotate; backup và retention reports/build cache cần vận hành thủ công có kiểm tra |
| Thấp | Copy wheel artifacts vào runtime giữ thêm layer không cần thiết | BuildKit bind mount wheel stage khi install; runtime không chứa wheel cache |

Web dùng một Uvicorn worker, exec-form CMD, `--limit-concurrency 8`, SDK timeout hiện có 60s và graceful timeout 70s, Compose stop grace 90s. Không trust forwarded headers từ nguồn tùy ý; `--no-proxy-headers` phù hợp hiện tại vì không có auth/absolute redirect cần scheme gốc. Frontend fetch `/api/chat` cùng origin; localhost trong Vite config chỉ dành development.

Daily giữ CMD một lần rồi thoát; Compose `restart: no`, stop grace 150s, max-duration 18000s, state backend `github-release`. Lock/retry/indexing/atomic checkpoint logic không đổi. Pipeline hiện tại chủ yếu lưu checkpoint/pending content/report, không tự tạo một raw staging archive đầy đủ mỗi lần chạy; bind `/app/data` cũng bảo toàn staging/processed nếu có. Không chạy job khi state chưa xác nhận; không dùng `--initialize-empty` hoặc reset/bootstrap lại Store hiện có.

## Kích thước và tài nguyên đo thực tế

Docker Engine 29.2.1, Compose plugin 5.0.2; chưa kiểm tra trên Compose v2 của Ubuntu. Cú pháp sử dụng thuộc Compose spec, không có `!reset`/tính năng v5 riêng.

| Image | `docker image inspect .Size` |
|---|---:|
| optibot-web:local | 61,608,258 bytes (~58.8 MiB) |
| optibot-daily:local | 60,190,266 bytes (~57.4 MiB) |
| caddy:2.11.2-alpine | 23,773,288 bytes (~22.7 MiB) |

Đây là số Docker Engine trả về, không phải dung lượng registry transfer hoặc tổng disk/cache. Snapshot idle sau smoke: web ~49.73 MiB, 0.20% CPU; Caddy ~9.477 MiB, 0.01% CPU. Không đo tải Gemini/indexing thật hoặc peak lúc build. Tổng limits khi chạy cả Daily ~1.125 GiB RAM, còn OS/Docker/page cache; CPU tổng limits >1 core nên các process sẽ tranh CPU. Không khẳng định VM 2 GiB đủ cho build Node + pip đồng thời. Nên build trên máy dev/CI rồi chuyển images sang VM; không build đồng thời Daily và web trên VM nhỏ.

SSD 32GiB cần tính cả Ubuntu, Docker layers/build cache và reports. Theo dõi `df -h`, `docker system df`, `du -sh data/vm`. Không dùng `docker system prune --volumes`. Chỉ xóa report cũ sau backup và xác định mục đích; checkpoint và pending upload không có TTL tự động.

## Lặp lại smoke test an toàn

Chạy ở root repository; không chạy Daily profile bằng `up`.

```bash
python -m scripts.prepare_deployment_smoke
# Không dùng `docker compose config` không có --quiet: có thể in secrets.
docker compose --env-file data/deployment-audit/audit.env config --quiet
docker compose --profile daily build
# Chỉ web + Caddy, fixture và loopback ports riêng.
docker compose -p optibot-audit --env-file data/deployment-audit/audit.env up -d --wait
curl --fail http://127.0.0.1:18080/api/health
curl --fail http://127.0.0.1:18080/
docker run --rm --network none -v "$PWD/tests/web_container_smoke.py:/app/container_smoke.py:ro" optibot-web:local python container_smoke.py
docker run --rm --network none -v "$PWD/tests/docker_smoke.py:/app/docker_smoke.py:ro" optibot-daily:local python docker_smoke.py
docker compose -p optibot-audit --env-file data/deployment-audit/audit.env --profile daily run --rm --no-deps daily python main.py --help
docker compose -p optibot-audit --env-file data/deployment-audit/audit.env down
```

Không gọi `/api/chat` với câu hợp lệ trên service fixture: key giả chỉ giúp kiểm tra startup, không phải giả lập Gemini server. Chat smoke trong image inject mock bằng TestClient. Test thiếu key chạy container Daily riêng với `GEMINI_API_KEY=` và `API_KEY=` nên dừng trước Gemini, exit 1; report audit vẫn tồn tại.

## Tài nguyên Azure cần tạo sau phê duyệt

- Resource Group; một Ubuntu 24.04 LTS VM đáp ứng 1 vCPU/2GiB, SKU tùy availability vùng.
- OS managed SSD 32GiB; VNet, subnet, NIC, NSG, Public IP nếu cần truy cập Internet.
- SSH key; rule 22 chỉ IP quản trị. Rule 443 chỉ IP demo/reviewer trước khi có abuse control. Rule 80 cần cân nhắc HTTP challenge/redirect khi bật TLS.
- Domain và DNS A record trỏ Public IP cho public HTTPS; không cần Redis/Kubernetes/database/ACR bắt buộc.

Không tạo resource, không thay Billing, không xác nhận giá/quota Azure trong audit.

## Lệnh triển khai dự kiến (CHƯA chạy trên Azure)

Cài Docker Engine và Compose plugin theo tài liệu Ubuntu chính thức. Clone đúng branch/commit đã review. Build images trên máy đủ RAM, `docker save`/`docker load` hoặc dùng registry hiện có; không cần tạo ACR mới.

```bash
# Trên máy build, tại repository đã review:
docker compose --profile daily build
docker save optibot-web:local optibot-daily:local caddy:2.11.2-alpine | gzip > optibot-images.tar.gz
# Chuyển archive và catalog hiện có bằng scp tới VM, không commit catalog/key.

# Trên VM (các bước thủ công sau review):
cd /opt/optibot
sudo docker load < optibot-images.tar.gz
install -d -m 755 data/web
install -d -m 750 data/vm data/vm/daily data/vm/daily-reports
# Ownership data/vm phải khớp DAILY_UID/DAILY_GID của host.
# Chuyển catalog được xác thực vào data/web/assistant-catalog.json, readable bởi UID 10001.
# Tạo .env từ .env.sample nếu chưa có; điền key/Store bằng editor an toàn.
chmod 600 .env
# SITE_ADDRESS=demo.example.com, HOST_BIND=0.0.0.0,
# HTTP_PORT=80, HTTPS_PORT=443 khi DNS/NSG và rủi ro public đã được xử lý.
docker compose config --quiet
docker compose up -d --no-build --wait web caddy
docker compose ps
curl --fail https://demo.example.com/api/health
docker compose logs --tail 100 web caddy
# Dừng web stack, giữ volumes:
docker compose down
```

`.env` chỉ được Compose đọc để inject whitelist biến server-side; không mount hoặc COPY vào image, không truyền GITHUB_TOKEN cho web. Catalog chứa identity mapping chứ không phải secret key; cần refresh read-only từ checkpoint khi ingestion thay đổi. Giữ bản cũ để rollback. Không publish cổng 8000 ra host.

### Đánh giá Cron tương lai, không migration

Nếu được duyệt chuyển scheduler: đối chiếu remote checkpoint mới nhất và lock, chọn DUY NHẤT một writer scheduler, chuyển ownership/scheduler có kế hoạch riêng. Không tự tắt Actions hiện tại. Cron UTC `0 1 * * *` tương đương 08:00 Asia/Ho_Chi_Minh chỉ khi host timezone UTC. Lệnh dự kiến có `flock -n`, `timeout --signal=TERM --kill-after=150s 19000s docker compose --profile daily run --rm --no-deps daily`; outer timeout cần wrapper biết tên container và `docker stop --time 150` để không để container mồ côi. Đây là thiết kế cần kiểm thử thêm, KHÔNG phải Cron entry sẵn dùng. Chưa cài Cron, chưa tạo GITHUB_TOKEN VM và chưa chạy Daily thật.

## Nguồn đối chiếu

- [Docker Compose container specification](https://docs.docker.com/reference/compose-file/container-spec/): resource limits, restart và logging.
- [Caddy Docker Compose](https://caddyserver.com/docs/running#docker-compose): persist /data và /config, proxy tới tên service/internal port.
- [Docker Engine trên Ubuntu](https://docs.docker.com/engine/install/ubuntu/): cài đặt VM sau phê duyệt.

READY cho local offline demonstration stack. **NOT READY để public deploy lên Azure** cho tới khi xác nhận NSG/access policy, DNS/TLS, VM smoke/resource tests và quy trình chuyển catalog. Daily migration là milestone riêng.

## Bổ sung pre-deploy: limiter, auth và catalog

- PASS: limiter global 10 POST/60s mặc định, configurable CHAT_RATE_LIMIT/CHAT_RATE_WINDOW_SECONDS, HTTP 429 + Retry-After; thread-safe, không dùng IP headers có thể spoof. Một process/worker; restart reset; không bảo đảm daily quota hoặc chống DDoS.
- PASS: Basic Auth tùy chọn qua CADDY_AUTH_FILE; thiếu/sai credentials 401, đúng 200, tắt auth 200. Enabled với hash trống validate fail (exit 1). Fixture HTTP chỉ dùng password giả; public phải HTTPS.
- PASS: read-only catalog GET từ checkpoint 900663648 có 399 ACTIVE identities theo state; không kiểm chứng lại document status bằng Gemini. Checksum/Store/URL validation và atomic replace giữ bản cũ khi lỗi. Có generated_at/provenance; chmod 644 cho UID 10001, mount directory read-only, reload mỗi request. Tests xác nhận đổi identity thấy ngay không restart. Refresh thủ công sau Actions, không sửa scheduler.
- PASS local: Compose/build/web/Caddy proxy, 378 pytest, 7 UI tests, 2 browser tests, compileall và offline Daily smoke. Không chạy Daily production hoặc gọi Gemini.
- FAIL security gate: Trivy còn HIGH trong cả ba image; xem báo cáo scan. NOT TESTED: Azure VM, HTTPS public/renewal và peak resource trên VM 2 GiB.

Kết luận vẫn **NOT READY cho public deploy** cho tới khi rủi ro scan được xử lý/review, rồi hoàn tất checklist VM/DNS/TLS. Không migration Daily Job.
