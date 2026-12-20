# Security Policy

## Supported Versions
| Version / Branch | Supported |
|------------------|-----------|
| `main` (latest)  | Yes       |
| Older commits / archived branches | No |

## Reporting a Vulnerability
Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, report suspected vulnerabilities privately through **GitHub Security Advisories** (`Security` tab -> `Report a vulnerability` on this repository).

Please include:
- A clear description of the vulnerability and affected component/endpoint.
- Steps to reproduce or minimal proof-of-concept using isolated local/test data only.
- Potential impact (e.g., unauthorized access, ledger integrity, data exposure).

## Response Targets
| Severity | Acknowledgement | Remediation Target (SLA) |
|----------|-----------------|--------------------------|
| Critical | <= 24 hours     | <= 48 hours              |
| High     | <= 48 hours     | <= 7 days                |
| Medium   | <= 5 business days | <= 30 days            |
| Low      | <= 10 business days | <= 90 days           |

## Governance & Related Documentation
- Security governance & policies: `docs/security-governance.md`
- STRIDE threat model & attack surface: `docs/stride-threat-model.md`
- Token storage architecture: `docs/threat-model.md`
- Vulnerability allowlist & expiry policy: `docs/security-allowlist.md`
- DAST triage & OWASP API Top 10 mapping: `docs/dast-zap.md`
