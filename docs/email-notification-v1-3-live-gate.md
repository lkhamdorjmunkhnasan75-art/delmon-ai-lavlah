# Email v1.3 — explicit single-job staging gate
Baseline 14847f2c1eaea1272ea1a8a9d227aacfb3e0436b: three CI workflows passed; PostgreSQL restricted real-login worker E2E and populated backup/restore passed (offline provider, disposable PostgreSQL 16 cluster). New v1.3 tests are pending verification.

## Worker staging connection and manual operation
Before activation: owner approves isolated host and verifies TLS/egress/network restrictions, secret access, deployed SHA, and recovery controls. Create staging LOGIN credentials only through a secure administrative channel, with dedicated inherited worker membership (INHERIT TRUE, SET FALSE, no admin option) and no producer/owner membership. Do not grant postgres/service_role credentials. Existing staging identity remains NOLOGIN without grants. Retain connection limit 1 and PostgreSQL 17 role limits 5s statement, 2s lock, 5s idle-in-transaction, 15s transaction, max_prepared_transactions=0.

Use trusted CA from staging dashboard, absolute path outside Git; securely inject LAVLAH_EMAIL_DB_PASSWORD and LAVLAH_EMAIL_DB_CA. Never echo credentials or include in process arguments. Do not set PGSERVICE/PGSERVICEFILE/PGHOSTADDR. Run:
    python -m lavlah.email_worker --check
This checks actual login identity, PG major, selected role/ACL boundary, server-observed TLS and effective limits; rolls back and does not read provider credentials, enqueue, claim or send. Host/network negative-vantage evidence is separate.

For one synthetic event, trusted producer obtains its job UUID and operator explicitly approves it after reconciling any restored history. Use scoped staging provider credential and approved staging mailbox via LAVLAH_EMAIL_RESEND_KEY and LAVLAH_EMAIL_STAGING_RECIPIENT. Operator enables LAVLAH_EMAIL_STAGING_SEND=approved for a single invocation:
    python -m lavlah.email_worker --job <approved-queue-job-uuid>
The worker aborts before external I/O if the head job differs (claim transaction rolls back); no skipping ahead and no blanket activation. A missing job returns empty. This is an application safeguard, not a database authorization proof against a compromised worker, nor a guarantee of exactly-once recovery. Keep all scheduling disabled and reconcile uncertain/provider outcomes; acceptance and mailbox delivery are separate. No automatic reruns on failures.

## Secret rotation
Legacy send-email-test v5 no longer reads EMAIL_TEST_TOKEN; install a new random 32-byte hex value as EMAIL_TEST_TOKEN_V2 in the staging dashboard Secrets only, remove the old secret after verifying cutover. Keep EMAIL_TEST_ENABLED_V2 disabled unless separately testing direct endpoint; do not enable direct endpoint for queue test. Do not send secret values in chat or Git. Existing RESEND_API_KEY unchanged. No live credential rotation or deployment performed by this v1.3 change.

No production, main change, merge, Minii Udam AI change, paid resource, or outbound mail. Live worker connectivity, actual secret rotation, negative network and credential boundary verification, and mailbox delivery remain open.
