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
