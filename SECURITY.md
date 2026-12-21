# Security

## Trust model

- The relay operator can read usage snapshots stored on the server.
  Self-host for privacy; shared-server users must be told this.
- Phone and writer tokens are separate, stored as SHA-256 hashes,
  and individually revocable. Pairing/invite codes are single-use
  (invites may allow N uses), expire, and are rate-limited.
- The public wake-check endpoint reveals only that a refresh is
  pending for an unguessable tenant id — no usage, no identity.
- Run the relay behind TLS. Plain HTTP is for trusted LAN testing
  only; the Android app warns when it is used.

## Reporting

Please report vulnerabilities privately to the repository owner
(GitHub security advisories) rather than in a public issue.
