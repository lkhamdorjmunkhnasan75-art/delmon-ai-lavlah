# T10.3.11 — DigitalOcean Sydney staging worker provisioning proposal

Status: prepared only; no cloud resource ordered, no credential issued, no network rule changed. Production NO-GO. Requires owner approval before any billed resource.

## Proposed instance
- Project: separate Delmon Lavlah staging worker; name lavlah-reviewer-staging-01
- Region: SYD1 (Sydney), matching Supabase staging geography
- Basic Regular, 1 vCPU, 1 GiB RAM, 25 GiB SSD, Ubuntu 24.04 LTS x86_64
- Public IPv4 and IPv6 enabled; expected base list price USD 6/month, subject to checkout region availability/tax. Do not select paid add-ons or backups without separate approval.
- SSH key only; MFA on provider account. No HTTP/HTTPS ingress. Cloud firewall inbound TCP 22 only from explicitly approved operator source or approved administrative VPN. Preserve recovery access before restricting SSH. Do not use 0.0.0.0/0 or ::/0 ingress.
- Verify actual outbound IPv4/IPv6 source addresses, not just assigned/reserved IPs. Restrict Supabase database routes to verified worker source and separately authorized recovery routes; record previous configuration and confirm rollback via control plane. Never change Minii Udam AI.
- Use direct staging DB endpoint on TCP 5432 and TLS certificate/hostname validation. No transaction pooler, no administrative DB credential on worker.
- Enable unattended security updates and monitor memory, disk and failures. Dedicated non-login OS service account; no sudo; root-owned read-only application checkout; no shared collector credentials. No public listener.

## First boot and validation
Operator creates VM only after price approval, registers SSH public key through provider console, verifies account/host fingerprints. Install minimal OS updates, Python 3, CA certificates and Git. Create dedicated service account. Obtain pinned checkout of PR #36 with read-only repository access, remove checkout credential from runtime, verify SHA b8ab253284ea135082882f9faa0644e436255ac7 or later explicitly reviewed SHA. Obtain Supabase staging trusted CA from its dashboard. Keep CA and runtime secrets outside repository; root-owned configuration and restricted service permissions.
Run the credential-free probe as service user:
    python3 -m lavlah.staging_worker_preflight --ca-file /etc/lavlah/staging-ca.pem
Record actual positive TLS result from worker and negative network result from an independent non-worker vantage. Verify source IP and firewall deny reasons separately; a failed probe alone is insufficient.
Do not enable database LOGIN or membership until these gates and secret-storage isolation are reviewed. Use a disposable synthetic principal and approved operator for actual reviewer session checks, timeouts and emergency revocation. Do not reuse postgres/service_role secrets. No credentials in chat, Git, command-line arguments or logs. The four DB timeout defaults are defense in depth, not a hard security boundary against arbitrary session SQL.
No deployment of the existing loopback-only synthetic pilot without a separately reviewed staging runtime adaptation. A01 A02 A05 A12 remain open. No merge.
 
Pricing sources checked 2026-11-28:
https://www.digitalocean.com/pricing/droplets
https://docs.digitalocean.com/platform/regional-availability/
https://docs.digitalocean.com/products/networking/reserved-ips/how-to/outbound-traffic/
https://supabase.com/docs/guides/platform/network-restrictions
