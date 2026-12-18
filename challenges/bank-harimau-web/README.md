# Bank Harimau Web Challenges

New Bank Harimau DMZ web stack built from the four challenges in `challenge.zip`.
All four applications are public on `10.30.10.40`; the CMDI app has a deliberate
Docker-socket escape and hosts the Hack The Box style user/root flag flow.

| Hostname | Port | App | Purpose |
| --- | ---: | --- | --- |
| `network.bankharimau.lab` | 31443 | Atlas Networks netcheck | CMDI user shell + Docker-socket escape to host `root.txt` |
| `portal.bankharimau.lab` | 31444 | Meridian employee portal | SQLi dead end: no flag or useful credentials |
| `files.bankharimau.lab` | 31445 | Horizon Vault | Path traversal; `user.txt` + pivot credential document |
| `news.bankharimau.lab` | 31446 | Pinnacle Press | Stored XSS + admin bot; `user.txt` on `/admin` |

## Flags

- `user.txt` (`red-user`): same user-level flag exposed through the intended
  web paths in CMDI, traversal, and XSS. SQLi deliberately reveals nothing.
- `root.txt` (`red-root`): host-only `/root/root.txt` on `DMZ01`; readable only
  after CMDI command injection + Docker-socket escape.

No flag values are baked into images or the clean template. The OxBlood runner
writes `/opt/oxblood/bank-web/.env` and `/root/root.txt` at baseline/seed time.

## Local quick start

```bash
cd challenges/bank-harimau-web
cp .env.example .env
# Set USER_FLAG and adjust PUBLIC_IP/INTERNAL_IP for your local test host.
./scripts/gen-certs.sh
docker compose up -d --build
./scripts/seed-all.sh
```

Clean template / baseline scripts:

```bash
./scripts/build-template.sh    # inside clean Debian build VM
./scripts/create-baseline.sh   # pull-only baseline test
```

The OxBlood runner uses `compose.registry.yaml` with `--pull never --no-build`
and start/restore commands from the scenario.
