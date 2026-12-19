# Checklist triển khai Azure VM — chưa thực hiện deployment

**Trạng thái: NOT READY để public deploy.** Hoàn tất kiểm thử container local; còn HIGH vulnerabilities và kiểm chứng Azure/TLS. Không thực hiện checklist này trước khi review rủi ro scan và phê duyệt deployment. Giữ nguyên Actions Daily Job; không cài Cron ingestion trên VM.

## 1. Review trước khi tạo tài nguyên

- [ ] Review commit/CI của branch `chore/azure-vm-deployment-readiness`.
- [ ] Đọc [security scan](deployment-security-scan.md), xử lý hoặc chấp nhận có ghi nhận những HIGH còn lại; không coi build/scan thành công là không có CVE.
- [ ] Chọn region/SKU đáp ứng Ubuntu 24.04, 1 vCPU, 2 GiB, OS SSD 32 GiB; kiểm tra quota và chi phí trực tiếp trên Azure.
- [ ] Chuẩn bị Resource Group, VNet/subnet, NIC, NSG, Public IP nếu dùng Internet, domain/DNS A record. Chưa tạo trong milestone này.

## 2. VM, SSH và NSG

- [ ] SSH public key, không password login; chỉ mở TCP 22 từ IP quản trị.
- [ ] TCP 443 giới hạn IP demo/reviewer; Basic Auth vẫn bật. Chỉ mở TCP 80 theo nhu cầu ACME HTTP challenge và redirect. Không mở 8000/2019.
- [ ] Ubuntu security updates, reboot nếu cần; kiểm tra `df -h`, RAM và timezone (`timedatectl`). Không cài thêm scheduler.
- [ ] Cài Docker Engine/Compose plugin theo [hướng dẫn Ubuntu chính thức](https://docs.docker.com/engine/install/ubuntu/); chạy `docker version`, `docker compose version`. Docker group tương đương quyền root; chỉ cấp cho quản trị viên.

## 3. Chuyển source và images

Build trên máy đủ RAM, không build đồng thời Node/pip trên VM 2 GiB:

```bash
docker compose --profile daily build
docker compose build caddy
docker image inspect optibot-web:local optibot-daily:local
# Lấy tên image Caddy kèm digest từ compose.yaml đã review.
docker save optibot-web:local optibot-daily:local optibot-caddy:local | gzip > optibot-images.tar.gz
sha256sum optibot-images.tar.gz
scp optibot-images.tar.gz admin@VM:/opt/optibot/
```

- [ ] Chuyển source/config đúng commit tới `/opt/optibot`, không chuyển `.env` qua Git.
- [ ] Verify archive checksum trên VM và `docker load < optibot-images.tar.gz`.
- [ ] Image pin Caddy trong Compose phải resolve được sau load; có thể `docker compose build caddy` nếu digest metadata không được giữ bởi archive. Không tự đổi tag/digest.

## 4. Catalog: cung cấp và refresh, không upload lại dữ liệu

Trên máy quản trị có Python dependencies và GitHub CLI đã đăng nhập:

```bash
python -m scripts.prepare_chat_catalog --repository phuchau26/cinder-lattice
sha256sum data/web/assistant-catalog.json
scp data/web/assistant-catalog.json admin@VM:/opt/optibot/data/web/assistant-catalog.incoming
```

- [ ] Trước đó tạo `data/web` mode 755 trên VM; catalog không chứa API key nhưng chỉ chuyển qua SSH.
- [ ] So sánh checksum file incoming; giữ bản catalog cũ ngoài thư mục serve để rollback.
- [ ] `chmod 644 data/web/assistant-catalog.incoming`, rồi `mv data/web/assistant-catalog.incoming data/web/assistant-catalog.json` trong cùng filesystem để replace atomic.
- [ ] Compose mount **directory** read-only, không bind riêng file; inode mới sẽ được backend đọc ở request kế tiếp.
- [ ] Refresh thủ công sau khi Actions Daily Job hoàn tất; không thay scheduler. Dùng một người/process refresh tại một thời điểm (`flock` nếu cần); không chạy hai publisher catalog song song.
- [ ] Mỗi snapshot có `generated_at` và `source_checkpoint.asset_id/sha256`; đối chiếu checkpoint mới nhất khi demo. Lỗi tải/checksum/Store/URL giữ nguyên catalog cũ, trả exit khác 0. Không ghi đè catalog bằng file lỗi.

Catalog stale có thể khiến citation của document mới không resolve và assistant từ chối. Refresh giảm vấn đề này nhưng không bảo đảm đồng bộ tức thì trong lúc Daily đang thay document. Không tạo Store hay bootstrap lại. Không cần GitHub token trong Web container; refresh chạy từ máy quản trị. Script catalog chỉ GET GitHub và không gọi Gemini.

## 5. Secrets, Basic Auth và limiter

```bash
test -e .env || cp .env.sample .env
chmod 600 .env
# Tạo bcrypt hash bằng prompt, không đặt password trong command/history:
docker compose run --rm --no-deps caddy caddy hash-password
```

Điền bằng editor an toàn:

```dotenv
# Key và Store hiện có, không dùng literal placeholder khi deploy.
GEMINI_API_KEY=...
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_FILE_SEARCH_STORE_NAME=...
SITE_ADDRESS=demo.example.com
HOST_BIND=0.0.0.0
HTTP_PORT=80
HTTPS_PORT=443
CADDY_AUTH_FILE=./deploy/auth.enabled.caddy
BASIC_AUTH_USER=support
# Giá trị bcrypt thực tế; single quotes giữ nguyên ký tự $ trong Compose .env.
BASIC_AUTH_HASH='...'
CHAT_RATE_LIMIT=10
CHAT_RATE_WINDOW_SECONDS=60
```

- [ ] Không `VITE_` secrets; không in `docker compose config` đầy đủ, chỉ dùng `--quiet`.
- [ ] Bật auth cho public demo, password mạnh không trùng key. Chỉ dùng Basic Auth qua HTTPS; thử HTTP local chỉ dùng fixture.
- [ ] Tắt auth bằng `CADDY_AUTH_FILE=./deploy/auth.disabled.caddy` **chỉ khi loopback hoặc NSG hạn chế đã được review**. Không cần rebuild; recreate Caddy sau khi đổi environment/mount.
- [ ] Auth bật mà hash trống khiến Caddy validate/start thất bại; không tự chuyển sang public.
- [ ] Limiter là sliding window **toàn bộ process**, mặc định 10 POST/60s, trả 429 + Retry-After trước assistant. Cả validation failure cũng tính; health không tính. Không tin X-Forwarded-For. Một worker, một instance; restart reset counters. Đây không phải global quota cap theo ngày hoặc giải pháp DDoS/multi-instance.

## 6. Khởi động web và HTTPS

```bash
docker compose config --quiet
docker compose up -d --no-build --wait web caddy
docker compose ps
docker compose logs --tail 100 web caddy
# Không credentials: phải 401 khi auth bật.
curl -I https://demo.example.com/
# curl prompt password thay vì đặt password trong command/history:
curl --fail --user support https://demo.example.com/api/health
```

- [ ] DNS đúng Public IP, NSG/ports cho ACME; kiểm chứng certificate chain bằng browser/curl không dùng `-k`.
- [ ] Không dùng key/password thật trên HTTP hoặc gửi trong query string.
- [ ] Kiểm tra frontend/assets/citations cards và request validation; không gọi Gemini thật trong milestone audit này.
- [ ] Health 200 chỉ chứng minh server/catalog startup, không xác nhận Gemini credentials, quota hay retrieval.
- [ ] Kiểm tra restart/recreate, caddy_data/caddy_config volumes và log rotation. Không `down -v`.

## 7. Vận hành và rollback

- [ ] Ghi image IDs, commit, catalog checkpoint ID và backup `.env` qua kênh an toàn; không backup secrets vào Git.
- [ ] Theo dõi `docker stats`, `df -h`, `docker system df`; xử lý build cache/report retention có kiểm tra, không prune volumes.
- [ ] Rollback bằng image trước + catalog trước, `docker compose up -d --no-build web caddy`; không restore/reset Store hoặc remote checkpoint.
- [ ] Giữ Actions Daily Job nguyên vẹn; profile `daily` không nằm trong lệnh `up` của VM. Không cài Cron hoặc truyền GITHUB_TOKEN vào web.
- [ ] Re-scan khi đổi image; còn HIGH findings chưa review thì không gọi production readiness là PASS.
