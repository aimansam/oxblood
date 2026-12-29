# Blue scoring plan: investigate, then fix

Status: **proposal, nothing built.** First scenario: Bank Harimau. Written 2026-12-30.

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
| 2 | Blue's account `it_admin` is only in *Remote Management Users* | It can sign in to DC01, but by Windows' normal rules cannot read the Security log or change an account (**check**) |
| 3 | Nothing in the app gives Blue the `it_admin` password | The referee has to hand it out |
| 4 | The "source IP" flag says `10.30.10.40`, the web server's public address | Traffic from the web server to DC01 should show its internal address, `10.30.40.40` (**check**) |
| 5 | Nothing in the scenario turns on remote access on WS01, and `svc_app` gets rights only on DC01 | Red's workstation step may be impossible as described (**check**) |
| 6 | No Sysmon is installed, although `template-attack-chain.md` says so | Blue has only the standard Windows logs |
| 7 | Blue has no account on the web, file and backup servers | Their logs cannot be read |
| 8 | "Detect lateral movement" has no flag, and "contained" is never tested | One objective cannot be done, another proves nothing |
| 9 | `POST /drills/{id}/milestones` gives a Blue player up to 65 points for saying "detected" or "contained" | Points without proof (not on the team scoreboard) |

## How a round works
1. **Investigate, from the start.** Blue reads the logs and answers questions on the mission page.
2. **Fix, from minute 30**, or as soon as Red submits the workstation flag. The referee can open it earlier.
   Until then Blue cannot change anything, so Red always gets to play.
3. **Keep it running.** The server checks the bank's services every minute.
4. **Report.** When play stops, Blue has 15 minutes to write a short incident report.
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
One form on the mission page, one report per side or team. In a team the captain, who is the incident lead, sends it in. The referee marks each part 0, 10 or 20, with a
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
| Red against Blue without teams | Yes, the first correct answer counts for the side | Yes | Yes |
| 2 teams | Yes | Yes | Yes |
| 4 or 6 teams | Yes, worth double (400) | Yes | No |

With 4 or 6 teams, several Blue teams share the same machines, so one team's fix would count for all. The bank
cannot give each match its own machines: its firewall image does not allow copies, and one bank range needs
19 GB of the host's 31 GB.

## Steps
Each step can be released on its own. Stop after any of them and the app still works.

| Step | What | Done when |
|---|---|---|
| 1. Check the real machines | Build one bank range on Proxmox without players. Play Red's path, note what each log shows, test Blue's rights, then clean up | Every **check** above has an answer, and Q1 to Q6 can each be read from a log |
| 2. Close the hole | Remove the self-claimed points (problem 9) | A player gets a refusal, with a test |
| 3. Repair the scenario | Log rights for `it_admin`, a read-only account on the Linux servers, `it_fix`, readable web and file logs, whatever step 1 finds on WS01 | Red's whole path and every Blue log work by hand |
| 4. Questions | Questions in the scenario file, answer box, log reading, points, report. The three Blue flags go | A trial round scores all six |
| 5. Fixes and services | Opening time, **Check my fix**, service check, referee controls | Each fix passes, and fails again when undone |
| 6. Report and review | Report form, referee marking, the timeline shown after the last round | A marked report reaches the scoreboard and the exercise report |
| 7. Trial with people | One Red and one Blue team of students, two rounds with a swap, then a short questionnaire | Both sides can reach at least half their points, and the students can say why they got them |
| 8. Hospital | The same with its own questions | As step 7 |

**Saved machines:** step 3 changes the machines, so the bank's version goes up and its seven saved machines are
built again. That happens once if steps 3 to 5 share a release. Hospital's stay until step 8.

## What changes in the code
- **Scenario file:** a `blue` section with questions, fixes and services, added to `schemas/scenario.schema.json`.
  Players never receive the answers. Exercises that already exist keep their flags.
- **Database:** migration `0047` for a round's tasks, tries and observed events. Points go into the existing
  ledger (`drill_score_events`) with the new kinds `answer`, `fix`, `service`
  and `report`.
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
  three reports per round.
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

## Decisions for you
1. **Fixing opens after 30 minutes or Red's workstation flag.** Recommended. Later gives Red more room.
2. **Half points when Red never reached a step.** Recommended. The other choice is none, which punishes Blue for a
   weak Red team.
3. **4 or 6 teams get questions only.** Recommended for the bank. Fixes for many teams need a smaller scenario
   that can be copied.
4. **The report is worth 100 of 500 and a referee marks it.** Recommended. It is a job skill that nearly every
   source asks for and that the server cannot check.
