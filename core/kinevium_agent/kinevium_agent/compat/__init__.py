"""Compatibility layer for Ubuntu's python3-websockets and python3-cryptography.

Ubuntu 22.04 and 24.04 ship different versions of both libraries, and the websockets API
changed between major versions. The rest of the agent must import these libraries ONLY
through this package (design §15.2, D60).

Phase 0 issue: implement the minimal surface (TLS server/client with client-certificate
verification, send/receive/close; key generation, self-signed certificate, SHA-256 fingerprint),
validate it against the exact apt versions on both releases and both architectures, and refuse
to start on an untested major version.
"""

# Major versions validated in CI. Filled in by the Phase 0 compat issue.
TESTED_WEBSOCKETS_MAJORS: frozenset[int] = frozenset()
TESTED_CRYPTOGRAPHY_MAJORS: frozenset[int] = frozenset()
