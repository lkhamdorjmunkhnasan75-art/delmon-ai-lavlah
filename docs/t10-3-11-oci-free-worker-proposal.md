# T10.3.11 — zero-cost OCI staging worker alternative
Reviewed 2026-11-28. Proposal only; no resource created, no credentials or network change. Supersedes paid-server recommendation for the initial staging trial only. Production NO-GO.

Choose OCI Free Tier, not Pay As You Go. Select Sydney (ap-sydney-1) home region if available during signup; Always Free compute is home-region limited. Verify actual signup and shape capacity before committing to a region. Card and phone verification may be required; owner completes verification directly. No payment details in chat. Do not upgrade or select trial-only resources without explicit approval.

Proposed VM: VM.Standard.A1.Flex, 1 OCPU, 2 GB RAM, 50 GB boot volume, Always Free-eligible Ubuntu ARM64 image. Current free-account aggregate allowance: 1,500 OCPU-hours and 9,000 GB-hours monthly (approximately 2 OCPU/12 GB continuously), 200 GB total block storage. Confirm console estimate and IP allocation costs before provisioning. A1 capacity is not guaranteed. Idle instances may be reclaimed; do not manufacture utilization. Rebuild from pinned repository, not local VM data. If no capacity, stop and reassess; never silently upgrade.

Use the existing host gate and TLS preflight. Configure dedicated VCN/NSG, approved operator-only SSH, no public service listener, stable verified IPv4/IPv6 egress, and preserve recovery access before restricting the staging DB. Do not use shared admin keys or public credentials. Validate the ARM64 Python dependency lock against available reviewed wheels; do not disable hash checking or assume x86 hashes apply. Credential-free network probe uses Python standard library and is architecture-independent. Actual reviewer login remains NOLOGIN until independent host, network, secret isolation and runtime gates pass. No change to Minii Udam AI or main. No merge.

Sources:
https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm
https://docs.oracle.com/en-us/iaas/Content/GSG/Tasks/signingup_topic-Sign_Up_for_Free_Oracle_Cloud_Promotion.htm
https://www.oracle.com/cloud/free/faq/
https://docs.oracle.com/en-us/iaas/Content/Network/Concepts/ipv6.htm
