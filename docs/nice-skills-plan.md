# NICE skills plan: positions, and which work skills a student practised

Status: **steps 1 to 5 built, step 6 waits for [the Blue scoring plan](blue-scoring-plan.md).** Written 2026-12-30. How to use it: [Competition mode](competition.md#positions-and-skills). A teacher still has to review which step counts for which skill.

## Goal
Points say who won. They do not tell a student or a teacher what was learned. After an exercise, each student
should see which work skills they practised, with the proof, in words employers and schools also use. In a team,
each student also gets a position, as in a real security team, and a hint which one to try next.

The words come from **NICE**, the US government's catalogue of cyber security jobs, version 2.2.0 [1]. Each job
is a list of *Tasks* (what the work is), *Knowledge* and *Skills* (what the person needs). NICE's own guide says
students can use it to develop skills, and names a "lab-based demonstration" as one way to assess them [2].
An exercise on our range is such a lab.

## Three jobs
| Side | NICE job | Code |
|---|---|---|
| Red | Vulnerability Analysis, which includes authorised penetration testing | PD-WRL-007 |
| Blue | Defensive Cybersecurity | PD-WRL-001 |
| Blue | Incident Response | PD-WRL-003 |

NICE 2.2.0 has no job called "penetration tester" or "red team". Vulnerability Analysis is the closest. Because
teams swap sides, every student gets to work in all three.

## What each step counts for
Every code below was checked against NIST's data file [1]: it exists and belongs to the job of that side. Which
code fits which step is **our own choice**, and a teacher should review it.

### Red, both scenarios
| Bank flag | Hospital flag | Task | Skill |
|---|---|---|---|
| `red-user` | `red-hospital-portal` | T1118 Identify vulnerabilities | S0656 Assessing application vulnerabilities |
| `red-root` | `red-hospital-portal` | T1091 Perform authorized penetration testing on enterprise network assets | S0532 Analyzing software configurations |
| `red-workstation-lateral` | `red-hospital-workstation` | T1091 | S0544 Recognizing vulnerabilities |
| `red-file-access`, `red-backup-access`: open to anyone by a wrong setting | `red-hospital-records`, `red-hospital-backups` | T1118 | S0532 |

### Blue, from the Blue scoring plan
| Step | Task | Skill |
|---|---|---|
| Q1, Q2: where from, which account | T1252 Determine the scope, urgency, and impact of cyber defense incidents | S0866 Performing log file analysis |
| Q3, Q6: document download, backup copied | T1391 Reconstruct malicious attacks | S0866 |
| Q4, Q5: sign-ins on DC01 | T1391 | S0859 Performing event correlation |
| F1, F2: stop stolen accounts | T1109 Resolve cyber defense incidents | S0806 Performing incident responses |
| F3, F4: close share and backup | T1371 Mitigate potential cyber defense incidents, T1548 Determine adequacy of access controls | S0806 |
| Incident report, 60 of 100 or more | T1316 Document cyber defense incidents from initial detection through final resolution, T1332 Produce incident findings reports | S0863 Performing incident analysis |

- **Blue's three flags of today count for nothing here.** They are files anyone can open, so they prove no skill.
  Until Blue has its questions, Blue sees "not measured yet".
- **Keeping services running is not counted.** They also stay up when Blue does nothing.
- **Knowledge is not counted.** A flag shows that someone did something, not what they know.

### How much of each job this covers
| Job | Tasks | Skills |
|---|---|---|
| Vulnerability Analysis | 2 of 15 | 3 of 18 |
| Defensive Cybersecurity, once Blue is built | 2 of 43 | 3 of 38 |
| Incident Response, once Blue is built | 5 of 29 | 2 of 23 |

A few codes belong to more than one job in NICE. Each is counted once, for the job of the side that did it. The screens show these numbers, so nobody takes
one exercise for a full training. They also tell which scenario to build next.

## Positions in the team
Each student gets one Red and one Blue position, because teams swap sides.

| Side | Position | Leads these steps | Skills it shows |
|---|---|---|---|
| Red | **External tester** | Bank: `red-user`, `red-root`. Hospital: `red-hospital-portal` | S0656 assessing application vulnerabilities, S0532 analyzing software configurations |
| Red | **Internal tester** | The workstation, file server and backup flags | S0544 recognizing vulnerabilities, S0532 analyzing software configurations |
| Blue | **Log analyst** | Questions Q1 to Q6 | S0866 log file analysis, S0859 event correlation |
| Blue | **Responder** | Fixes F1 to F4 | S0806 performing incident responses |
| Blue | **Incident lead** | Submits the answers, writes the incident report | S0863 incident analysis |

The names are ours, chosen to be easy to understand. The NICE codes behind them are official.

Red is split by **where** the target is, not by the kind of service, because the range has more than websites:

| Position | Bank | Hospital |
|---|---|---|
| External tester: what can be reached from outside, up to control of that server | Four web applications, Docker | WordPress, Drupal, then Rocket.Chat, Webmin and Docker behind them |
| Internal tester: everything after that | Windows remote access (WinRM), domain accounts, file sharing (SMB), backup (rsync) | The same |

**Not recorded yet:** signing in to DC01 (WinRM and the domain) and the hospital's Cacti have no Red flag, so the
app cannot see that a student did it. A Red flag on DC01 would close the bigger gap. It is not part of this plan.

- **A guide, not a lock.** Everyone can still do every step, so a team is not stuck when someone is absent.
- **The teacher chooses**, on the Players page, before the exercise or between rounds. **Fill in positions** spreads
  them by the table below, only where one is missing, and the teacher changes what they like.
- **The incident lead is the captain.** There is one person for both, so *Make captain* also makes someone incident lead.
- **Points do not depend on positions.** Leaving them empty is allowed, and everything else still works.
- **Team exercises only.** Without teams, players work on their own and lead every step.

| Players in the team | Red | Blue |
|---|---|---|
| 1 | Both positions | All three |
| 2 | One each | One log analyst, the captain is responder and incident lead |
| 3 | Two external testers, one internal tester | One each |
| 4 or more | Shared out evenly, external tester first | One responder, the captain is incident lead, everyone else log analyst |

**Until the Blue plan is built**, Blue positions can be chosen and are shown, but their skills say "not measured yet".

### Next position
After an exercise the teacher sees one suggestion per side for each student, with the reason: "Next Blue position:
Responder. Not tried yet." The rule is simple, so that it can be explained:

1. first a position the student has never had;
2. then the one with the most skills still at *Not yet* or *Shown by your team*;
3. if that is equal, the one they had longest ago.

It suggests what to **learn next**, not which job suits the student. One exercise covers too little of a job for
that. The teacher decides, and *Fill in positions* uses the suggestions when there are any.

## Evidence, not a grade
NICE's data file gives no levels such as beginner or expert, so the app does not invent them. For each skill it
shows one of three states:

| State | Meaning |
|---|---|
| **Shown by you** | You did a step that counts for it, with the exercise, the step and the time |
| **Shown by your team** | A teammate did it while you were in the team |
| **Not yet** | You had the chance, but the step was not done |

### Team answers: who did it
Today the app only knows who pressed *Submit*. For Red any member can, for Blue only the captain. That stays.
New is one question **after a correct answer**, so it never slows the race for points:

1. The answer is right and the team gets its points at once, as now.
2. The submitter sees **Who worked on this?** with the names of the team. Already ticked are the students whose
   position leads that step, and for Red the submitter too. The submitter checks it and presses *Save*.
3. The named players get *Shown by you*, the rest of the team *Shown by your team*.

- **Skipped:** the ticks are not used, because nobody confirmed them. Red credits the submitter, Blue only the team.
- **Changing it:** the submitter until the round ends, a referee at any time in the report. Who set it last, and when, is kept.
- **Only names from that team, in that round.** Points never change.
- Wrong answers, and flags the team already has, do not ask.
- In exercises without teams there is no question: the submitter gets the credit.

## What people see
| Who | Where | What |
|---|---|---|
| Student, before play | Mission page | "Your position: external tester", with one sentence on what that person does. It names no machine or weakness |
| Student, during play | Mission page | After a step is done: "You practised: log file analysis". Never before, because it would give the step away |
| Student, afterwards | New page **My skills** | The three jobs with their skills, state and proof, over all exercises. Can be printed |
| Teacher (leader, admin) | Exercise report | Table of students and skills, the skills nobody showed, and the next position for each student. Also as a CSV file |
| Teacher | Players page | Choosing positions, and the same My skills page for one student |
| Whoever sets up an exercise | Wizard, scenario card | "Trains 2 tasks and 3 skills of Vulnerability Analysis" |

Students see only their own record. Every screen shows the skill in plain words first and the code small behind it.
A printout says **Practice record** and names NICE 2.2.0 as the source. It is not a certificate, and it does not
suggest that NIST approved it.

## Accounts decide how long a record lasts
Accounts made for one exercise are deleted after cleanup, unless that is switched off. Then:

- the positions and skills are saved in that exercise's final roster, next to the points, so the teacher's report keeps them;
- the student has no **My skills** page any more, and a new account starts empty, so there is no next position.

To follow a class over a year, each student needs one lasting account. The app can do this today: create the
accounts once and pick them from the list. The wizard will say so when it is about to delete accounts.

## Steps
None of them touches Proxmox or needs new Windows machines. Each can be released on its own.

| Step | What | Done when |
|---|---|---|
| 1. Labels | A small file with the statements and positions we use, and on every Red flag in both scenarios its NICE codes and position | A test fails on an unknown code or position, or a code from another job. A teacher has reviewed the tables above |
| 2. Positions | Choosing them on the Players page, *Fill in positions*, the position on the mission page | Tests cover teams of 1 to 6, a changed captain, a player who leaves, and a swap |
| 3. Record | Work out who showed what, **Who worked on this?**, saving it when accounts are deleted | Tests cover solo play, teams, *Skip*, a swap, a deleted account and a referee's correction |
| 4. Student | Line on the mission page, **My skills**, printing | A student sees their own record and is refused someone else's |
| 5. Teacher | Report table, CSV, next position, Players page, wizard and scenario card | The report names the skills nobody showed and gives a reason for each suggestion |
| 6. Blue | Codes and positions on questions, fixes and the incident report | Comes with steps 4 to 6 of the Blue scoring plan |

Steps 1 to 5 are one piece of work, shown before anything is committed.

## What changes in the code
- **Data:** `schemas/nice.json` with the version, the three jobs, the five positions and only the statements we use. NIST's full file is
  2.7 MB and is not needed while the app runs, so the app never has to contact NIST.
- **Scenario file:** an optional `nice` list and `position` per flag in `schemas/scenario.schema.json`. This is a text change, so the
  scenario version and the saved Windows machines stay as they are.
- **Database:** one migration. The labels are copied to the exercise's flags when it is created, so a later change
  does not rewrite old results. The names from **Who worked on this?** are stored with the answer. Positions are
  stored with the player in the exercise; the incident lead is read from the captain, so the two cannot differ.
- **Server:** one service that reads correct answers and returns skills with proof. The report, the final roster and
  `GET /api/v2/skills/mine` use it.
- **Old exercises:** they have no labels and show "no skills recorded".

## Risks
- **Our matching may be wrong.** Hence the teacher's review in step 1, and "our own choice" next to the tables.
- **Someone can tick a name that did nothing**, or leave the suggested ticks as they are. It gives no points, and the
  referee can correct it.
- **A position can hide a gap.** Someone who is always external tester never learns the rest. Hence the next position.
- **NICE is American and gets new versions.** The version is stored with each exercise. If you must follow a
  national or school syllabus, its codes can be added beside NICE in the same file.

## Decisions
Agreed on 2026-12-30: the five positions, the teacher chooses them, **Who worked on this?** after a correct team
answer, and Red first with Blue joining later.

Still open:
1. **Lasting accounts for classes.** Recommended for students who play more than once: without one, there is no
   **My skills** page after cleanup and no next position. Keep one-time accounts for open events.
2. **Who reviews the matching** of steps to skills. A teacher who knows the course is best.

## Sources
1. NIST, [NICE Framework, current version 2.2.0](https://www.nist.gov/itl/applied-cybersecurity/nice/nice-framework-resource-center/nice-framework-current-versions), 28 April 2025, with the [data file](https://csrc.nist.gov/csrc/media/Projects/cprt/documents/nice/v2-2-0_nf_components.json) used for the checks and counts above
2. NIST, [SP 800-181 Revision 1](https://csrc.nist.gov/pubs/sp/800/181/r1/final), November 2020, sections 1 and 3.3. Organizations outside the US government may use it voluntarily, it has no copyright in the
   United States, and NIST appreciates being named
