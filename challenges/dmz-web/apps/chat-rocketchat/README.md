# Rocket.Chat 3.13.1 (CVE-2021-48022)

This app uses the pinned upstream image `rocketchat/rocket.chat:3.13.1` and
`mongo:4.0`. No custom Dockerfile is required.

The compose service only exposes port 3000 internally. Nginx publishes
`https://chat.bankharimau.lab:16373` on `10.30.40.40`.

Seeded IT/admin message content is inserted by `scripts/seed-rocketchat.sh`.
The message must live in the `GENERAL` room (`rid=GENERAL`) for the published
unauthenticated `livechat:loadHistory` PoC to be deterministic.
