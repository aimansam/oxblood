# 03 — Internal Chat: Rocket.Chat

## Target

- URL: `https://chat.pantaidamai.lab:16373`
- Container: `chat-rocketchat`
- Host bind: `${INTERNAL_IP}:16373` only
- Stack: Rocket.Chat `3.13.1` + MongoDB
- CVE: **CVE-2021-48022**
- Outcome: unauthenticated read of room message history, revealing Webmin
  admin credentials
- Flag: **none** — the chat message contains the credential, not a flag

## Vulnerability

Rocket.Chat versions 0.61.0 before 3.11.4, 3.12.x before 3.12.4 and 3.13.x
before 3.13.2 allow unauthenticated access to room messages through LiveChat
methods:

1. `livechat:registerGuest` mints a guest token.
2. `livechat:loadHistory` accepts a target `rid` without membership checks.

The public PoC uses `rid=GENERAL`. Internal DNS only resolves this hostname on
`10.30.40.40`.

## Seed prerequisites

- Complete Rocket.Chat first-run setup and create the admin account from `.env`.
- Seed normal users/channels and an IT admin message in `GENERAL` containing:

```text
Webmin: https://itadmin.pantaidamai.lab:30251
webmin admin: <WEBMIN_ADMIN_USER> / <WEBMIN_ADMIN_PASSWORD>
```

- For the Hospital Pantai Damai scenario, the OxBlood runner also posts a second `GENERAL`
  message with the domain pivot credential:

```text
Domain service account for WinRM maintenance: svc_portal / PortalSvc@2026! (dc01.pantai.lab)
```

- The Webmin credentials must match the stack seed. Neither message contains a flag.

## Exploit outline (lab)

1. From an internal-VLAN host, resolve `chat.pantaidamai.lab`.
2. Mint a guest token via `POST /api/v1/method.callAnon/<anything>` with a
   JSON-encoded `livechat:registerGuest` message.
3. Call `livechat:loadHistory` with the guest token and `rid: "GENERAL"`.
4. Read the IT/admin message and extract the Webmin URL and credentials.

Reference: projectdiscovery nuclei template `rocketchat-unauth-access` and
Securify disclosure “RocketChat — Unauthenticated access to messages”.

## Expected result

- Webmin credential disclosure.
- No shell required at this stage.
- Webmin login is the next step.
