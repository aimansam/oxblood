# Bank Harimau Web Writeups

1. **network.bankharimau.lab:31443 — Atlas Networks CMDI**
   - `POST /api/lookup` with `domain=$(...)` bypasses the `;|&` filter.
   - Read user flag: `cat /home/user/user.txt`.
   - Docker socket escape: use Docker CLI + `/var/run/docker.sock` to start a
     short-lived helper with host `/` mounted and read `/host/root/root.txt`.
2. **portal.bankharimau.lab:31444 — Meridian SQLi (dead end)**
   - SQL injection in `login.php`; only synthetic employee/memo data is seeded.
   - No flag, no pivot credential, no chain-useful information.
3. **files.bankharimau.lab:31445 — Horizon Vault traversal**
   - `/download?file=....//....//home/user/user.txt` bypasses one-pass `../`
     stripping and reads the user flag.
   - `documents/it-handover.txt` exposes the `svc_app` pivot credential.
4. **news.bankharimau.lab:31446 — Pinnacle Press XSS**
   - Stored XSS in comments; `/report` sends the admin bot to the post.
   - Admin cookie renders `user.txt` on `/admin`.
