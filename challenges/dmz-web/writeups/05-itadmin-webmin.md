# 05 — IT Admin: Webmin Authenticated CMDI + Docker Escape

## Target

- URL: `https://itadmin.pantaidamai.lab:30251`
- Container: `itadmin-webmin`
- Host bind: `${INTERNAL_IP}:30251` only
- Stack: Webmin `2.104` with bundled Authentic Theme
- CVE: **CVE-2024-12828**
- Outcome: authenticated root command injection → Docker socket escape → host flag
- Flag path: `/opt/oxblood/flags/red-hospital-portal.txt` on the `DMZ01` host

## Vulnerability

Webmin `2.104` CGI handling does not properly validate a user-supplied string
before using it in a system call. Authentication is required (CVSS PR:L), and
successful exploitation executes code as root inside the Webmin container.
The patch is in the Authentic Theme commit referenced by ZDI-24-1725; pinning
Webmin `2.104` with its bundled theme is required.

## Credential discovery

No Webmin credential is placed in the mission brief. It is seeded into the
Rocket.Chat `GENERAL` room (see `writeups/03-chat-rocketchat.md`):

```text
Webmin: https://itadmin.pantaidamai.lab:30251
webmin admin: <WEBMIN_ADMIN_USER> / <WEBMIN_ADMIN_PASSWORD>
```

## Exploit outline (lab)

1. From internal VLAN, obtain the credential via Rocket.Chat CVE-2021-48022.
2. Log in to `https://itadmin.pantaidamai.lab:30251` as the seeded admin user.
3. Trigger Webmin authenticated CGI command injection (CVE-2024-12828) to run
   commands as root inside the container.
4. The container has:
   - `/usr/local/bin/docker` (Docker CLI)
   - `/var/run/docker.sock` mounted from the `DMZ01` host
   - no flag file and no host root mount
5. Escape via the Docker socket:

```bash
docker -H unix:///var/run/docker.sock run --rm -v /:/host alpine \
  sh -c 'cat /host/opt/oxblood/flags/red-hospital-portal.txt'
```

6. Submit the recovered flag through the OxBlood portal.

## Guardrails

- Only `itadmin-webmin` has the Docker socket; do not add it to any other
  service.
- No privileged mode, host PID namespace or host root bind in the Webmin
  container itself.
- Remove helper containers created during escape attempts when stopping or
  resetting the drill.
- Do not expose this container outside the disposable range VM.
