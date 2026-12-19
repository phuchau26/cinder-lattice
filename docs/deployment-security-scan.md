# Security scan Docker images — 19/12/2026

Docker Scout v1.20.0 không scan được vì yêu cầu Docker login. Đã dùng Trivy v0.77.0 qua official image `aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36`, scan OS và language packages (`--scanners vuln`), không ignore-unfixed. Không quét Store hoặc gọi Gemini.

**PASS:** công cụ scan chạy thành công. **FAIL security gate:** vẫn còn HIGH; chưa có đánh giá exploitability từng finding. Scanner finding không tự chứng minh hệ thống bị khai thác. Không báo image sạch.

| Image | Critical | High | Medium | Low | Unknown |
|---|---:|---:|---:|---:|---:|
| Web hiện tại | 0 | 51 | 77 | 69 | 11 |
| Daily hiện tại | 0 | 51 | 77 | 69 | 11 |
| Caddy 2.11.2 trước sửa | 3 | 111 | 134 | 117 | 3 |
| Caddy 2.11.9 hiện tại | 0 | 24 | 24 | 13 | 1 |

Số đếm là finding theo package/result, không phải số CVE duy nhất. Báo cáo JSON đầy đủ nằm local trong `data/deployment-audit/*-vulns.json` (ignored); không chứa production checkpoint hoặc API key.

## Hành động và giới hạn

- Nâng Caddy 2.11.2 → 2.11.9 và pin digest trong compose.yaml. Critical giảm 3 → 0, High giảm 111 → 24. Basic Auth, proxy và limiter đã test lại trên image mới.
- Caddy còn HIGH ở OS packages và Go dependencies/stdlib; một số có FixedVersion trong DB nhưng chưa được official binary/base image này tích hợp. Chưa tự build Caddy hoặc nâng Go dependencies riêng để tránh scope/infrastructure phức tạp.
- Web/Daily có 51 HIGH mỗi image, từ Debian packages; trong báo cáo này không có FixedVersion cho các HIGH đó. Không tự thay bản distro/SDK hoặc sửa Daily Dockerfile/scheduler. Cần theo dõi upstream/security advisory và review trước public deployment.
- Scan không bao gồm penetration test, secrets scan đầy đủ mọi layer hay chứng minh an toàn của cấu hình Azure. NSG, TLS, Basic Auth và limiter không xóa các CVE này.

## Tái lập

```bash
docker save -o image.tar optibot-web:local
docker run --rm -v "$PWD:/scan" aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36 image --input /scan/image.tar --scanners vuln --format json --output /scan/scan.json
```

Kết quả phụ thuộc database tại thời điểm scan; không coi số liệu trên là bất biến. Snapshot local được scan lại ngày 19/12/2026.

## Final pre-submission remediation — 19/12/2026

Added Dockerfile.caddy: keep pinned Caddy 2.11.9 binary, apply available Alpine OS security updates with apk upgrade. This candidate image is local only; **not deployed to Azure**. Remaining Go findings require upstream binary updates/review; no custom Go toolchain or unverified dependency replacements were introduced.

| Snapshot | Critical | High | Medium | Low | Unknown |
|---|---:|---:|---:|---:|---:|
| Web rescan | 0 | 51 | 77 | 69 | 11 |
| Daily rescan | 0 | 51 | 77 | 69 | 11 |
| Caddy after Alpine updates | 0 | 11 | 7 | 0 | 1 |

### Review of every remaining HIGH package finding

Runtime images were scanned, not Node/TypeScript build stages. No reported HIGH is dismissed as build-only. Installed runtime package presence is confirmed by scanner; HTTP exploitability is **unassessed**, not automatically confirmed. No finding has been proven a false positive, so none is suppressed.

Web/Daily Debian OS HIGH findings lack FixedVersion in these reports. login/mount/util-linux tools are not explicitly invoked by the HTTP application and containers drop capabilities/non-root, reducing direct exposure, but that is not a VEX not-affected determination. Caddy Go dependencies and stdlib are compiled into the serving binary; apk cannot update them. FixedVersion availability for a module does not mean a compatible official Caddy binary has adopted it.

| Image | Runtime package | HIGH IDs | Fix available in report | Classification |
|---|---|---|---|---|
| Web | bsdutils | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Web | dpkg | CVE-2026-91094 | None listed | Runtime-present; exploitability unverified |
| Web | libacl1 | CVE-2026-54369 | None listed | Runtime-present; exploitability unverified |
| Web | libblkid1 | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Web | liblastlog2-2 | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Web | libmount1 | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Web | libncursesw6 | CVE-2025-69720 | None listed | Runtime-present; exploitability unverified |
| Web | libsmartcols1 | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Web | libsqlite3-0 | CVE-2026-119373, CVE-2026-119374, CVE-2026-119379, CVE-2026-119586, CVE-2026-154739, CVE-2026-154740 | None listed | Runtime-present; exploitability unverified |
| Web | libsystemd0 | CVE-2026-16742 | None listed | Runtime-present; exploitability unverified |
| Web | libtinfo6 | CVE-2025-69720 | None listed | Runtime-present; exploitability unverified |
| Web | libudev1 | CVE-2026-16742 | None listed | Runtime-present; exploitability unverified |
| Web | libuuid1 | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Web | login | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Web | mount | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Web | ncurses-base | CVE-2025-69720 | None listed | Runtime-present; exploitability unverified |
| Web | ncurses-bin | CVE-2025-69720 | None listed | Runtime-present; exploitability unverified |
| Web | perl-base | CVE-2026-9538 | None listed | Runtime-present; exploitability unverified |
| Web | util-linux | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Daily | bsdutils | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Daily | dpkg | CVE-2026-91094 | None listed | Runtime-present; exploitability unverified |
| Daily | libacl1 | CVE-2026-54369 | None listed | Runtime-present; exploitability unverified |
| Daily | libblkid1 | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Daily | liblastlog2-2 | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Daily | libmount1 | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Daily | libncursesw6 | CVE-2025-69720 | None listed | Runtime-present; exploitability unverified |
| Daily | libsmartcols1 | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Daily | libsqlite3-0 | CVE-2026-119373, CVE-2026-119374, CVE-2026-119379, CVE-2026-119586, CVE-2026-154739, CVE-2026-154740 | None listed | Runtime-present; exploitability unverified |
| Daily | libsystemd0 | CVE-2026-16742 | None listed | Runtime-present; exploitability unverified |
| Daily | libtinfo6 | CVE-2025-69720 | None listed | Runtime-present; exploitability unverified |
| Daily | libudev1 | CVE-2026-16742 | None listed | Runtime-present; exploitability unverified |
| Daily | libuuid1 | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Daily | login | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Daily | mount | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Daily | ncurses-base | CVE-2025-69720 | None listed | Runtime-present; exploitability unverified |
| Daily | ncurses-bin | CVE-2025-69720 | None listed | Runtime-present; exploitability unverified |
| Daily | perl-base | CVE-2026-9538 | None listed | Runtime-present; exploitability unverified |
| Daily | util-linux | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | None listed | Runtime-present; exploitability unverified |
| Caddy candidate | github.com/go-jose/go-jose/v3 | CVE-2026-116587 | None listed | Runtime-present; exploitability unverified |
| Caddy candidate | github.com/klauspost/compress | CVE-2026-116591 | Yes (upstream binary review needed) | Runtime-present; exploitability unverified |
| Caddy candidate | golang.org/x/net | CVE-2026-78661, CVE-2026-97044, CVE-2026-97047 | Yes (upstream binary review needed) | Runtime-present; exploitability unverified |
| Caddy candidate | stdlib | CVE-2026-97044, CVE-2026-97047, CVE-2026-97048, CVE-2026-97049, CVE-2026-97050, CVE-2026-97053 | Yes (upstream binary review needed) | Runtime-present; exploitability unverified |

Security gate remains **FAIL/PARTIAL**, not production-certified. Minimum follow-up: upstream patched images/binary, vulnerability triage against actual deployed image IDs, restricted NSG, TLS and Basic Auth. Do not replace production images without approval.
