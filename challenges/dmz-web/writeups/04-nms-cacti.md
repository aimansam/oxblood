# 04 — Internal Network Monitoring: Cacti

## Target

- URL: `https://nms.bankharimau.lab:25991`
- Container: `nms-cacti`
- Host bind: `${INTERNAL_IP}:25991` only
- Stack: Cacti `1.2.22` + MariaDB
- CVE: **CVE-2022-46169**
- Outcome: unauthenticated command injection / RCE inside container
- Flag: **none**, no Docker socket, no host mount

## Vulnerability

Cacti before `1.2.23` has an authentication bypass and command injection in
`remote_agent.php`:

- `get_client_addr()` trusts attacker-controlled forwarding headers, allowing a
  forged `Forwarded-For` / `X-Forwarded-For` value to pass the poller hostname
  check.
- `polldata` uses attacker-controlled `poller_id` in `proc_open` when a
  `poller_item` uses `POLLER_ACTION_SCRIPT_PHP` (`action = 2`).

## Seed prerequisites

- Cacti installed with database on `db-internal`.
- Admin credential from `.env`.
- A device and a poller item with action `2` (`POLLER_ACTION_SCRIPT_PHP`) must
  exist; seed with a normal built-in template such as Device Uptime.
- Hostname check requires the default poller entry for the Cacti host; verify
  with the public PoC during build validation.

## Exploit outline (lab)

1. Confirm Cacti 1.2.22 and enumerate reachable `host_id` / `local_data_id`
   values.
2. Send a request to `/remote_agent.php?action=polldata` with a spoofed
   forwarding header resolving to the Cacti host and a malicious `poller_id`
   such as `;id`.
3. Confirm command execution inside the Cacti container.
4. Confirm no access to host flags or Docker.

Reference: Cacti GHSA-6p93-p743-35gf, CISA KEV entry and public PoCs.

## Expected result

- Independent RCE inside `nms-cacti`.
- No flag access; not part of the host-flag chain.
