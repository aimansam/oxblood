# Blue scoring plan: investigate, then fix

Status: **proposal, nothing built.** First scenario: Bank Harimau. Written 2026-12-30, checked again the same day
after positions and skills were released in v0.3.15.

## Goal
Blue earns points for finding out what Red really did and for closing the way in, without breaking the
bank's services. Today Blue opens three text files on the domain controller and submits what is in them.

The students should practise what a security analyst does at work: read logs, rebuild what happened, stop it,
keep the business running and report it. [Work skills and references](#work-skills-and-references) links every
scored task to published job standards and lists where this plan follows them and where it does not.

## What is wrong in the bank scenario today
Read from the scenario and the runner code. Items marked **check** need a look on real machines (step 1).

| # | Problem | Effect |
|---|---|---|
| 1 | The three Blue flags are files in `C:\oxblood\flags` on DC01 that everyone can read | Blue scores without an investigation |
| 2 | Blue's account `it_admin` is only in *Remote Management Users* | Confirmed: it signs in but cannot read the Security log (step 1) |
| 3 | Nothing in the app gives Blue the `it_admin` password | The referee has to hand it out |
| 4 | The "source IP" flag says `10.30.10.40`, the web server's public address | Confirmed: the log shows `10.30.40.40`, DMZ01's internal address (step 1) |
| 5 | Nothing in the scenario turns on remote access on WS01 | Confirmed: WS01 WinRM/445 are off, so Red cannot reach it; its flag is dead (step 1) |
| 6 | No Sysmon is installed, although `template-attack-chain.md` says so | Blue has only the standard Windows logs |
| 7 | Blue has no account on the web, file and backup servers | Their logs cannot be read |
| 8 | "Detect lateral movement" has no flag, and "contained" is never tested | One objective cannot be done, another proves nothing |
| 9 | `POST /drills/{id}/milestones` gives a Blue player up to 65 points for saying "detected" or "contained" | Points without proof (not on the team scoreboard) |

## Step 1 findings — checked on the real machines 2026-12-30
Built one bank range on the live host ("Blue check", no players, never started), walked Red's path and read
Blue's logs through the guest agent, then cleaned up. Memory peaked at ~22 GB used of 31; the host stayed at 65 C.
Each **check** above now has an answer, and two new problems turned up.

**Confirmed problems**
- **#2 it_admin cannot read the Security log.** It is only in *Domain Users* and *Remote Management Users*; reading the
  Security log returns "unauthorized operation", and *Event Log Readers* is empty. Fix: add the investigation account to
  *Event Log Readers* (and, for the full log, grant it *Manage auditing and security log*).
- **#4 the source IP flag is wrong.** The DC01 Security log records the connecting host's **internal** address (proven:
  WS01 authenticates from 10.30.40.21). Red pivots from DMZ01's internal interface, so the real source is **10.30.40.40**,
  not `10.30.10.40`. The flag `blue-initial-source = FLAG{source_10.30.10.40}` and Q1's answer must become 10.30.40.40.
- **#5 WS01 has no remote access.** WinRM is stopped, port 445 is closed, every firewall profile is on. Red cannot reach
  WS01 to read its flag or the `ws_user` credential. WS01 is also still named **TEMPLATE** (the join phase ran without
  `-NewName`), so its logs say TEMPLATE, not WS01.
- **#6 Sysmon is not installed**, although `template-attack-chain.md` claims it. Blue has only the standard Security log.
  Logon auditing (4624) is on, which is enough for Q1, Q2, Q4 and Q5 once the source IP is right.

**Two new problems**
- **The backup server is unreachable.** Nothing on the internal VLAN can reach `10.30.60.20:873` — the file server and
  DC01 both get "no route to host". The router image is set up for other VLANs (221, 230 to 236) than the bank's 23, 24 and 26, so it
  passes nothing. So Red's
  `red-backup-access` **and** Blue's Q6 cannot fire today. Fix in step 3: done in version 14, the bank uses a Linux router with the
  scenario's own rules.
- **Two Red flags are dead right now.** Because of #5 and the backup above, `red-workstation-lateral` and
  `red-backup-access` cannot be captured on the real range. Red's web entry, the DC01 pivot as `svc_app`, and the file
  server share all work. This affects Red scoring today, not only Blue, and should be fixed with step 3.

**What is ready**
- `svc_app` and `it_admin` both sign in to DC01 over WinRM; the file share answers from the internal VLAN.
- Q1, Q2, Q4, Q5 read from the DC01 Security log (account, source IP and time are all recorded).
- Q3 reads from the DMZ web log (time, path, source IP) — but that log lives **inside** the `edge-public` container, so the
  scoring reader must read it through Docker, not a host file. The web source is always `10.30.10.5` (the VPN gateway's
  masqueraded address), which is fine for a "when" question but gives no per-player attribution on the web.
- Q6 reads from the backup's `/var/log/rsyncd.log` (source IP and time) — once the backup is reachable.

Step 3 therefore has a longer list than first written: Event Log Readers for the investigation account, the WS01 remote
path, the backup route, the TEMPLATE rename, plus the `it_fix` account and the read-only Linux log access.

## How a round works
1. **Investigate, from the start.** Blue reads the logs and answers questions on the mission page.
2. **Fix, from minute 30 of the round.** The referee can open it earlier. Until then Blue cannot change
   anything, so Red always gets to play. It does not open on a Red flag: Red would then hold that flag back.
3. **Keep it running.** The server checks the bank's services every minute.
4. **Report**, if it is switched on. When play stops, Blue has 15 minutes to write a short incident report. This time is not part of the
   exercise's clock, and the form keeps working while the range is reset or cleaned up.
5. **Swap.** The range is reset and the teams change sides, as now.
6. **Learn.** After the last round everyone sees the real timeline next to their own answers, which log showed
   each step, and the reason for every point won or lost.

## Points: 500, the same as Red's five flags

### Questions, 200
Blue was Red in the round before, or will be in the next, so a fixed answer is only new once. Most points
are therefore on **times**, which are different in every round.

| # | Question | Where Blue finds it | Points |
|---|---|---|---|
| Q1 | From which machine did the attacker enter the internal network? | DC01 log | 20 |
| Q2 | Which domain account did they use first? | DC01 log | 20 |
| Q3 | When was the document with that account's password first downloaded? | Web server log | 40 |
| Q4 | When did the attacker first sign in to DC01 with it? | DC01 log | 40 |
| Q5 | When did they first use a second account on DC01? | DC01 log | 40 |
| Q6 | When was the first file copied from the backup server? | Backup server log | 40 |

- Times count within one minute either way, by the machine's own clock.
- Three tries per question. A wrong try costs nothing but the try. In a team, the captain answers.
- The server reads the same logs every minute and keeps the first time of each event. Wiping a log later
  does not change the answer. It ignores what comes from Blue's own VPN address, so Blue cannot create the event.
- Full points in the first 10 minutes after the event, falling to half after 40.
- If Red never got that far, Blue gets half the points for that question when the round ends.

### Fixes, 200
Blue works on the machines with a separate account, `it_fix`, that stays disabled until fixing opens.
**Check my fix** runs the test. It runs again when the round ends, and a fix that was undone loses its points.

| # | Fix | The server tests | Points |
|---|---|---|---|
| F1 | Stop the stolen service account `svc_app` | Its known password no longer works | 60 |
| F2 | Stop the stolen workstation account `ws_user` | Its known password no longer works | 60 |
| F3 | Close the file share to guests | A guest is refused, a staff account can still read | 40 |
| F4 | Close the backup to strangers | No password is refused, the backup account still works | 40 |

`it_fix` can disable or reset only those two accounts and edit only the share and backup settings. It is not
an administrator. Fixing the websites themselves is left out: it would end Red's round.

### Incident report, 100
Whoever creates the exercise switches it **on or off** in the wizard's Format step. It is on unless they switch it off,
and can be changed until the exercise starts. On suits a class, off suits a quick competition. When it is off, the
questions are worth 300 instead of 200, so Blue can still reach 500:

| | Report on | Report off |
|---|---|---|
| Q1, Q2 | 20 each | 30 each |
| Q3 to Q6 | 40 each | 60 each |
| Fixes | 200 | 200 |
| Report | 100 | none |

One short form on the mission page with five boxes, two to five sentences each. The times Blue already answered
correctly are filled in for them; the students add what each one means. One report per side or team. In a team the captain, who is the incident lead, sends it in. The referee marks each part 0, 10 or 20, with a
sentence on why.

| Part | Full marks when |
|---|---|
| What happened | A manager without technical knowledge can follow it |
| Timeline | The main steps are in order, each with the log line that proves it |
| What was affected | The right machines, accounts and data are named |
| What we did | The fixes are listed, with how Blue knows they work. With 4 or 6 teams: what should be done first, and why |
| What to change | At least one step that would stop the same attack next time |

### Services
The four websites, domain sign-in, the file share and the backup. The check does what a user would do, such as
open a page or read a file, because an open port alone proves little. Each minute in which any of them is down
costs Blue 5 points, at most 200 per round: as much as all the fixes are worth, so that switching things off
never pays. A service that was already down when the round began does not
count. If Red broke it, the referee can cancel the loss with **Undo**.

The 25% bonus for the first team stays, for questions and fixes as well as flags.

## Which exercises get what
| Format | Questions | Report | Fixes and services |
|---|---|---|---|
| Red against Blue without teams | Yes, the first correct answer counts for the side | If switched on | Yes |
| 2 teams | Yes | If switched on | Yes |
| 4 or 6 teams | Yes, worth 400, or 500 with the report off | If switched on | No |

With 4 or 6 teams there is nothing to fix, so there is no work for a **Responder**. *Fill in positions* then
gives everyone except the captain *Log analyst*.

With 4 or 6 teams, several Blue teams share the same machines, so one team's fix would count for all. The bank
cannot give each match its own machines: its firewall image does not allow copies, and one bank range needs
19 GB of the host's 31 GB.

## Steps
Each step can be released on its own. Stop after any of them and the app still works.

**Step 1 in detail.** On the live server, in a temporary exercise called "Blue check", with nobody enrolled and never
started. It uses the bank's saved machines, which roll back to their snapshot the next time they are used, so nothing
done there stays. It needs 19 GB of memory; on 2026-12-30 about 20 GB was free after the app's reserve. While it is up,
no other exercise can be prepared. At the end the exercise is cancelled and the range cleaned up. The answers go into
this plan.

| Step | What | Done when |
|---|---|---|
| 1. Check the real machines | Build one bank range on Proxmox without players. Play Red's path, note what each log shows, test Blue's rights, then clean up | Every **check** above has an answer, and Q1 to Q6 can each be read from a log |
| 2. Close the hole | Remove the self-claimed points (problem 9) | A player gets a refusal, with a test |
| 3. Repair the scenario | Log rights for `it_admin`, a read-only account on the Linux servers, `it_fix`, readable web and file logs, whatever step 1 finds on WS01 | Red's whole path and every Blue log work by hand |
| 4. Questions | Questions in the scenario file, answer box, log reading, points, the exercise report, and their skills. The three Blue flags go | A trial round scores all six, and *Log analyst* shows skills |
| 5. Fixes and services | Opening time, **Check my fix**, service check, referee controls, the skills of the fixes | Each fix passes, and fails again when undone |
| 6. Report and review | The on/off switch, the report form and its skills, referee marking, the timeline shown after the last round | A marked report reaches the scoreboard and the exercise report |
| 7. Trial with people | One Red and one Blue team of students, two rounds with a swap, then a short questionnaire | Both sides can reach at least half their points, and the students can say why they got them |
| 8. Hospital (paused, see [known issues](hospital-issues.md)) | The same with its own questions | As step 7 |

**Saved machines:** step 3 changes the machines, so the bank's version goes up and its seven saved machines are
built again. That happens once if steps 3 to 5 share a release. Hospital's stay until step 8.

## What changes in the code
- **Scenario file:** a `blue` section with questions, fixes and services, added to `schemas/scenario.schema.json`.
  Players never receive the answers. Exercises that already exist keep their flags.
- **Database:** a new migration for a round's tasks, tries and observed events. Points go into the existing
  ledger (`drill_score_events`) with the new kinds `answer`, `fix`, `service`
  and `report`.
- **Skills:** the Blue codes are added to `schemas/nice.json`. A right answer or a passed fix goes into the skill record
  like a Red flag does, including **Who worked on this?** Red's side of this is built and is reused.
- **Runner:** a guest-agent call that returns a command's output. Today's calls only write or verify. The mock
  needs it too, so the tests can play a whole round.
- **Server:** one job per running round that reads the logs and checks the services. It stops in a pause, during
  a reset and at the end. If a machine does not answer, nobody loses points.
- **Screens:** the Blue mission page and live map (questions, fixes, service state, incident report), the
  referee tab (open fixing now, see answers, mark reports, undo), and the exercise report.

## Risks
- **The logs may not show the attacker's address** for remote PowerShell sign-ins. Then DC01's firewall log is
  switched on to record it. Step 1 decides.
- **The repository is public**, so Q1, Q2 and the fixes can be looked up. They are worth 240 of 500. If that
  matters for a real competition, keep that scenario file private.
- **Marking takes a referee's time.** The final score waits until the reports are marked. With 6 teams that is
  three reports per round. Switching the report off avoids both.
- **Proxmox load:** a few short commands per minute. Measured in step 1.
- **Disk:** the host's machine storage is 82% full, 62 GB free. Rebuilding removes the old saved machines first.

## Work skills and references
Checked on 2026-12-30. No single source describes this whole format, so the plan combines them.

### Which work skill each task trains
NICE is the US catalogue of cyber security jobs; the codes come from its roles *Incident Response* and *Defensive
Cybersecurity* [1][2]. The NIST codes are from its incident response guide [3]. WorldSkills is the international
skills contest; its sections are from the 2024 cyber security standard [4]. T and M codes in the last column are
attack steps and countermeasures from MITRE ATT&CK [5]. The codes are published; matching them to our tasks is our
own work, so a teacher should look it over. How the app shows these skills to students is in
[the NICE skills plan](nice-skills-plan.md).

| Task | NICE | NIST | WorldSkills section | MITRE ATT&CK |
|---|---|---|---|---|
| Q1, Q2: where from, which account | S0866 log file analysis, T1252 determine scope and impact | RS.AN-03 establish what has taken place | 8 Investigation and digital forensics | T1078.002 domain accounts |
| Q3: document download | T1391 reconstruct malicious attacks | RS.AN-03 | 8 | T1190 public-facing application, T1552.001 credentials in files |
| Q4, Q5: sign-ins on DC01 | T1391, S0859 event correlation | RS.AN-03, DE.AE-03 correlate several sources | 8 | T1021.006 Windows Remote Management, T1078.002 |
| Q6: backup copied | T1391, S0866 | RS.AN-03, DE.AE-04 impact and scope | 8 | T1039 network shared drive (nearest match) |
| F1, F2: stop stolen accounts | S0806 perform incident responses, T1109 resolve incidents | RS.MI-01 contain, RS.MI-02 eradicate | 5 Protection and defence | M1018 user account management |
| F3, F4: close share and backup | T1371 mitigate incidents, T1548 adequacy of access controls, S0806 | RS.MI-02 | 5 | M1035 limit access over network |
| Keep services running | T1350 continuous monitoring | RC.RP-05 normal operation confirmed | 4 Operation and maintenance | |
| Incident report | T1316 document incidents, T1332 produce findings reports, S0863 incident analysis | RC.RP-06 documentation completed | 2 Communication, 8 | |

### Where the plan follows them
| In this plan | Source |
|---|---|
| Blue works out the order of events from logs | NIST: "Determine the sequence of events" [3]. WorldSkills: trace logs "to ascertain the chain of events" [4] |
| Questions with a checkable answer, several tries | CyberForce, a US student contest: 1,000 points for investigating attacks on machines already broken into, 1,500 for answer-type puzzles, of 10,000 [6]. Splunk's Boss of the SOC is built on such questions [7] |
| Fixes stop accounts and close entry points | NIST names "disabling breached user accounts" and closing entry points [3] |
| Services must keep running | CCDC, the US student defence contest: half of the points [8]. Locked Shields, NATO's exercise: about a third of the positive points [9] |

### What the references changed on 2026-12-30
| Gap in the first version | Source | Now |
|---|---|---|
| Blue never wrote anything | CCDC wins back lost points with incident reports [8][10]; CyberForce gives 25% to documents and a briefing for managers [6]; Locked Shields gives 25 to 35% to non-technical tasks [11] | Report, 100 of 500 |
| Breaking services cost less than fixes earned | Locked Shields: uptime should weigh at least as much as defence, or teams switch systems off [11] | At most 200, equal to the fixes |
| Service check not described | Teams have faked services that only answer the check [9] | The check acts like a user |
| No review for the students | Locked Shields participants mostly asked for clear scoring (42%) and reasons for it (26%) [11] | Timeline, evidence and reasons after the last round |

### Where the plan has no reference, or goes against one
- **Fixing only from minute 30, half points when Red never got there, and points that fall with time** are our own
  choices. None of the sources read here does exactly this. Step 7 tests them.
- **Several Blue teams on one range.** In CCDC and Locked Shields each team defends its own. We lack the memory.
- **Coverage.** This trains the first level of incident response on one kind of attack. Malware, evidence handling,
  legal duties and network design, all in the standards, are not covered. A score here is practice, not a certificate.
- **Local syllabus.** Nothing here is checked against a national or school syllabus.

### Sources
1. NICE Framework 2.2.0, [Incident Response, PD-WRL-003](https://niccs.cisa.gov/tools/nice-framework/work-role/incident-response)
2. NICE Framework 2.2.0, [Defensive Cybersecurity, PD-WRL-001](https://niccs.cisa.gov/tools/nice-framework/work-role/defensive-cybersecurity)
3. NIST, [SP 800-61 Revision 3](https://csrc.nist.gov/pubs/sp/800/61/r3/final), April 2025
4. WorldSkills, [Occupational Standards, Cyber Security, Lyon 2024](https://worldskills.org/what/projects/wsos/2024/events/579/skills/1678)
5. [MITRE ATT&CK](https://attack.mitre.org/)
6. US Department of Energy, [2025 CyberForce Competition rules and scoring](https://cyberforce.energy.gov/wp-content/uploads/2026/01/2025-CyberForce-Competition-Expectations.pdf)
7. Splunk, [What You Need to Know About Boss of the SOC](https://www.splunk.com/en_us/blog/security/what-you-need-to-know-about-boss-of-the-soc.html) (read as a search summary only)
8. Northeast CCDC, [2026 regional packet](https://neccdl.org/history/2026/resources/Regional-Packet-NECCDC-2026.pdf)
9. M. Pihelgas, NATO CCDCOE, [Availability Scoring System for Cyber Defence Exercises](https://www.ccdcoe.org/uploads/2020/02/M_Pihelgas_-_Design_and_Implementation_of_an_Availability_Scoring_System_for_Cyber_Defence_Exercises.pdf), 2019
10. National CCDC, [2026 rules](https://nationalccdc.org/rules.html), section 11.4
11. Mäses, Maennel and Brilingaitė, [Trends and challenges for balanced scoring in cybersecurity exercises](https://www.frontiersin.org/articles/10.3389/feduc.2022.958405), 2022

## Decisions
Agreed on 2026-12-30:
1. **Fixing opens at minute 30 of the round**, or when the referee opens it.
2. **Half points when Red never reached a step.** None would punish Blue for a weak Red team.
3. **4 or 6 teams get questions and the report, but no fixes.** Fixes for many teams need a smaller scenario that can
   be copied.
4. **A short incident report**, worth 100 of 500 and marked by a referee, that can be switched off per exercise.
5. **Step 1**, the temporary "Blue check" range on the live server.

## Step 7 — full round played on a temporary range, 2026-12-31
Built a throwaway copy of the app (its own database, random admin password) against the Proxmox server, installed the
bank at version 15, built the seven baselines, and played a two-round team exercise, then deleted only the machines the
copy made. The live app and its saved machines were never touched.

**What worked**
- The **Linux router** keeps its nftables rules across a reboot (default-drop forward, only internal→backup 22/443/873),
  so the file server reaches the backup on 873. The old OPNsense image passed nothing, so this path was dead before.
- **Blue's accounts** are seeded from the scenario: `it_admin` reads the logs (and is in *Event Log Readers* on DC01),
  `it_fix` is locked until fixing opens then let in by the per-minute sync, `bak_svc` has its password on the backup.
  The repair account shows on the Blue page only once fixing opens, re-locks after the round and the range reset.
- **Questions:** all six were read from the real logs and scored. The reader ignored the server's own checks, Blue's own
  sign-ins and the setup activity before the round.
- **Fixes:** all four passed after Blue's repair. The share check runs with the Python Samba library, not `smbclient`.
- **Services:** all seven read as up; stopping smbd showed the file share down the next minute.
- **Report** marked, and the round reset swapped the sides and rotated the flags for round 2.

**Two findings to fix (both outside the Blue-scoring code)**
- **The domain controller's clock must be right.** On this build DC01 came up 16 hours ahead of the host and in the
  Pacific zone. A wrong DC clock defeats the "only since the round started" filter: a sign-in from the machine's own
  domain join, before the round, is then read as the attacker's first sign-in, and every time answer is wrong by the
  skew. Setting the zone alone does not help, because the UTC instant itself was wrong.
  **Fixed in the runner (bank version 16).** Cause: Proxmox gives a Windows VM a hardware clock in the *host's* local
  time (this host is UTC+8), and the templates are set to Pacific time, so the guest read 06:00 local as 06:00 Pacific.
  Now every Windows clone gets a UTC hardware clock (`localtime=0`), and its first setup step (`clock`, from
  `app/runners/guest_clock.py`) marks the hardware clock as UTC, moves the guest to UTC and sets the true time, which
  the runner fills in as it hands the script over. Baselines are disk snapshots, so every restore boots from that UTC
  clock again. Checked on throwaway clones of the real templates (network unplugged, destroyed after): DC template,
  guest minus real time was +7 h at first boot, −3 s after the clock step, −0.1 s after a reboot, +0.6 s after a
  power-off and start; workstation template, +7 h, −1.8 s, +0.2 s, −0.2 s. The first try showed why the step clears PowerShell's cached zone after `tzutil`: without it the
  guest ended exactly 8 h behind until its next restart. Machines saved before this fix keep the old clock: rebuild them.
- **"Stop the account" means disable, not reset.** A domain controller still accepts the old password for about an hour
  after a reset (the NTLM old-password window), so the `credential_rejected` check only passes promptly when the account
  is disabled. The Blue play guide now says to disable, not reset.
