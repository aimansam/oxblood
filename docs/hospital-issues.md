# Hospital Pantai Damai: known issues

**Status, 2026-12-31: paused.** All work goes into the bank scenario. The hospital's scenario file and its web stack
([challenges/dmz-web](../challenges/dmz-web)) stay in the repository, but it is being uninstalled from the live server.
Work through this list before it is installed again. Add new hospital problems here.

No exercise has ever been played on the hospital. Its machines were built and saved on 2026-12-18 (scenario version 2),
but nobody walked Red's path or read Blue's logs on them. So each issue below says how we know it:

- **In the files:** read in the scenario or the code; certain.
- **Same as the bank:** seen on the bank's real machines on 2026-12-30. The hospital has the same setup, so expect it,
  but check it on a real hospital range.

## Red's path

| # | Problem | How we know | Fix |
|---|---|---|---|
| 1 | **WS01 cannot be reached.** Nothing turns on WinRM or opens ports 5985 and 445, so `red-hospital-workstation` and the `clin_user` password on WS01 cannot be reached | In the files; seen on the bank | Add the bank's `enable-remote-access` phase to WS01, with `pantai\svc_portal` |
| 2 | **The backup server cannot be reached.** The router image (`tpl-opnsense`) is set up for the networks 221 and 230 to 236, but the scenario uses 23, 24 and 26, so it passes nothing and `red-hospital-backups` cannot be captured | Seen on a copy of the router image on 2026-12-31 | Use the bank's Linux router: `template: tpl-debian-base`, without `network_mode: trunk`. The rules in `routing_policy` then apply |
| 3 | **WS01 keeps the name TEMPLATE.** It joins the domain without `-NewName WS01`, so the logs name the wrong machine | In the files; seen on the bank | Add `-NewName WS01` to the join |

## Blue's investigation

| # | Problem | How we know | Fix |
|---|---|---|---|
| 4 | **`blue-hospital-source` has a wrong answer**, `10.30.10.42`. No machine has that address. DMZ01 is `10.30.10.40` outside and `10.30.40.40` inside, and DC01 records the inside one | In the files; the log's behaviour was seen on the bank | Becomes a question with the answer `10.30.40.40` |
| 5 | **Blue cannot read DC01's Security log.** `hos_admin` is only in *Remote Management Users* | In the files; seen on the bank | Add `hos_admin` to *Event Log Readers* |
| 6 | **Blue has no account on the Linux servers.** They used to get the bank's `it_admin`; since bank version 14 the accounts come from `blue.accounts` in the scenario, which the hospital does not have | In the files | Add `blue.accounts` with `hos_admin`, a repair account and a backup account |
| 7 | **The three Blue flags are still the old kind**: fixed values that anyone can read in this public repository, planted on DC01 | In the files | Replace them with questions, as in the bank |

## Blue scoring

The hospital has no Blue questions, fixes or service checks, so Blue can only earn its three old flags. A first version
was committed in `1bec0cf` and taken out again in `562c47b`, because it was copied from the bank and did not fit:

- **There is no handover document.** In the bank, the first stolen password is in a document on the website, and the log
  reader searches the web log for the word "handover". In the hospital, `svc_portal` leaks in a **Rocket.Chat** message, so
  the questions "from which address" and "when was the document downloaded" could never be answered. The reader needs a
  new source for the chat, or other questions.
- **Every web visitor has the address `10.30.10.5`**, the VPN gateway. The web log cannot tell who attacked.
- **The order of the accounts is different.** `svc_portal` is used first. `clin_user` comes from a file on WS01
  (`C:\oxblood\clin_user.txt`), so the second sign-in means something else than in the bank.
- **The service checks used addresses that do not exist**, such as `http://localhost/careers/`. The real sites are
  `careers.pantaidamai.lab` on port 17321 and `investors.pantaidamai.lab` on port 24683. Chat (16373), Webmin (30251)
  and Cacti (25991) answer only from inside.
- **The backup check used an account, `bak_svc`, that nothing creates.** `blue.accounts.backup` creates one.
- **Website checks need `address`.** The site names do not resolve on the web server itself, so each check needs the
  server's own address (`10.30.10.40`) next to the real `https://` address.

## Before it comes back
1. Finish the bank first: its router, round and scoring fixes are reused here.
2. Fix issues 1 to 7 and raise the scenario to version 3. `tests/test_dmz_web_runner.py` checks the version number.
3. Build one hospital range on Proxmox (about 19 GB of memory), walk Red's whole path and write down what each log shows.
4. Only then write the questions, fixes and service checks, from those logs.
5. Install it again from **Organizations → Install scenario**. This builds new saved machines.
