# Security policy

## Reporting a vulnerability

Please **do not open a public issue** for security problems.

Report privately through GitHub: **Security → Advisories → Report a vulnerability** on this repository. Include what you found, how to reproduce it, and the impact you expect. We'll acknowledge the report, keep you updated, and credit you in the advisory unless you prefer otherwise.

## Supported versions

KINEVIUM is **pre-alpha**. No release is supported yet; reports against `main` are welcome.

## Scope and limits

KINEVIUM is a development and inspection tool. It is **not** a safety system: it does not replace emergency stops, interlocks, operator training or a robot's own safety controls.

Areas we especially want reports on:

- workspace trust bypass (project code, Git hooks/filters or plug-ins executing on open);
- sandbox escape or access to files outside a granted scope;
- agent pairing, certificate pinning or authentication weaknesses;
- permission or approval bypass for target operations, including AI-requested ones;
- credentials or excluded data leaking into logs, recordings, exports, Git or AI tool results.

## How security is reviewed

Security work follows the threat model in [docs/security/threat-model.md](docs/security/threat-model.md). Review means a **documented self-review** by the maintainers, **automated scanning** in CI, and a **public call for review** before 1.0. We do not describe KINEVIUM as "audited" unless an external review has actually taken place.

Findings from scanning and reviews are recorded, with severity, owner and remediation or residual-risk decision, in the [security findings register](docs/security/findings.md).
