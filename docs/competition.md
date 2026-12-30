# Running a team competition

A drill can hold up to **20 players in 2, 4 or 6 teams**. Teams swap sides between rounds, so every
team attacks once and defends once; points from all rounds are added up.

## Before the event
1. **Create the exercise** from an organization (Organizations → Create exercise). The wizard's
   **Format** step decides how it is played, before anything is built:
   - **Free play**: Red and Blue on one shared range.
   - **Team competition**: 2, 4 or 6 teams, 1 or 2 rounds (sides swapped), and the range layout: one
     shared range, or one copy per match. The step shows the memory the choice needs against what the
     node has free (the same check Prepare uses) and refuses *one range per match* for a scenario whose
     router cannot make copies. The layout cannot change once a range exists.
   Teams and rounds are created in the same step, so there is nothing to set up by hand afterwards.
2. **Add players while the range builds.** The Provision step shows how many machines are running and, below it,
   the same *Add players* tools as the **Players** page, which also shows how many seats are filled and
   what Start still needs. There are no invitation links: players are created for you.
   - **Paste names** (admins and operators): one name per line. Put a team after a comma to place people,
     like `Ana Smith, Bravo` (a tab works too, so a spreadsheet column pastes cleanly); lines without a team
     go to the team picked above the box. Each person gets an account with a generated password and is
     enrolled at once. A mistyped team is named before anything is created, and a list longer than the
     free seats is refused. Copy the credentials sheet or download the CSV before leaving the page,
     because the passwords are not shown again. They stay on the Players page until you press Done, sign out or
     reload, and it reminds you about unsaved ones when you open another exercise. Hand each player their username and password. **The
     first time they sign in they must choose their own password** (at least 10 characters, not their
     username); until they do, nothing else in the app is available to them.
   - **Test players** (admins and operators): one Red and one Blue test account for a dry run; each click adds another pair. In
     a team exercise they join the smallest attacking team and a team it plays.
   Existing accounts can still be added from the team cards.
   On a plain Red against Blue exercise, **Create teams** on the Players page makes the teams and plans both
   rounds; **Remove the teams** undoes it until the exercise starts.
3. **Competition → Rounds** shows the plan. Round 1 has the first half of the teams as red and the
   second half as blue; round 2 swaps them. Until the first round starts you can change the **number of
   rounds**. Optionally set a **freeze time** for each round.
4. When the range is ready, press **Start exercise** in the same window, or later from Exercises
   (Prepare range, then Start).

## During a round
- Rounds start only while the exercise is running, not before its start, in a pause or after the end.
- **Start round** makes the team sides live: each player sees the machines of their team's side.
- Players submit flags on the live map. A flag scores **once per team per round**, only for the side
  the team plays, with the usual time decay. The first team to capture a flag in a round gets a
  25% bonus. More than 10 attempts a minute are refused.
- A pause stops the round clock too: flags lose no points while the exercise is paused.
- Operators use **Scoreboard and points** to add or remove points (1 to 10,000 at a time). A written reason
  is mandatory and every change stays in the ledger with the operator's name and time. **Undo** cancels a
  operator's change with an opposite entry, in the round it was counted in; both stay in the ledger. Points
  given while no round is running are in the total and in the *Other* column.
- After a round's **freeze time** (or **Freeze now**), players see the scoreboard as it was at that moment.
  Operators always see live points. Finishing the round reveals everything, and so does the end of the
  exercise, which finishes the running round.
- **Scoreboard** in the menu shows the standings *as the players see them*, so during a freeze it shows the frozen
  points to operators too. **Show live points** reveals the real ones until the next freeze. Use it on your own
  screen only. **Big screen** opens the same standings in large type for a projector and never shows points
  that are frozen. The Competition page always shows operators the live points.
- Ties are broken by whichever team reached its score first. Teams without points share a place.
- Starting and finishing a round is recorded in the exercise's timeline.
- Once the exercise is stopped, **Reports** has the result, what each team and player did, who captured which flag and
  when, and the operator's changes that were not undone. Times are playing time, without the pauses. While the exercise
  runs, its report shows no points.

## One range per match
By default every team shares one range. With 4 or 6 teams the Players page offers **One range per match**
(choose it before preparing; it cannot change once a range exists). Teams are paired as the side swap
pairs them (Alpha with Charlie, Bravo with Delta, ...) and each pair gets its own copy of the range:
VLANs shifted by 20 per copy, VM names prefixed `M2-`, `M3-`, and its own snapshot baselines. Preparing
builds the copies one after another, stopping the drill stops all of them, and **Reset range** resets all
of them. A player's machine list and console follow their team's copy; operators can open any copy.

Memory scales with the number of matches. Preparing first checks the scenario's RAM times the match
count against what the node has free and refuses with the numbers before anything is built (it does
not block when the node cannot report its memory). A scenario whose router is an OPNsense image cannot make copies (its VLANs are
fixed inside the image) and preparation fails with that message.

Flags then become **per team**: each team's value is planted only on its own copy. Submitting another
team's value scores nothing and adds a zero-point "possible flag sharing" note to the ledger. Flags with
no machine, and flags that are not red/blue, keep one value for everyone.

## Flags per round
Starting a round gives every flag that lives on a machine a new value, `FLAG{<name>_r<round>_<hex>}`,
derived from a per-drill secret. The value is written to the machine first and saved only when that
worked, so a flag whose planting failed (it is tried twice) keeps its old value, and the page asks you to
**Re-plant flags**. It also names flags that *nobody can score* until then: after a reset the machine is back to
the scenario's value while the server still expects the last round's.
The value goes where players find it: `C:\oxblood\flags\<name>.txt` on Windows, `/opt/oxblood/flags/<name>.txt`
on Linux, and for the Bank Harimau web machine the challenge containers (`user.txt`, a few seconds
while they restart) and `/root/root.txt`.
Flags with no machine, or drills with no prepared range, are left alone. Run **Reset range** before the
round: a reset rolls the machines back to their baseline, which holds the scenario's original files.
A player who submits a previous round's value is told it is from an earlier round.

## First sign-in with a handed-out password
A password generated for a player (paste names) is temporary. Signing in with it gives a token that can
only change the password (15 minutes, no access to any exercise data); the web app shows *Choose your
password* and nothing else until it is done. Then the player gets a normal session, and the handed-out
password stops working. Test players keep the password you were shown, since they are throwaway, and
A wrong current password answers 400
(not 401, which the app reads as an expired session).

A player who forgot their password gets another one from an admin or an operator: **New password** next to their
name on the Players page. It works the same way: shown once, and changed at the next sign-in.

## Accounts are deleted after cleanup
Accounts created *for an exercise* (pasted names, test players) are marked with it. When the
exercise is stopped or cancelled and its range is cleaned up, they are **deleted**, unless you untick
*Delete the accounts made for this exercise* (in the wizard's Format step, or on the Players page).

- Accounts picked from the existing list are never removed, nor any account enrolled in another live
  exercise. An account made for one exercise that still plays in another is deleted when that one is cleaned up.
- Deleting an account also deletes that player's own submissions and scores. The team ledger keeps its
  points (only the link to the player is cleared), and a **final roster** (username, side, team, points)
  is saved first, on every exercise the player was in, and shown on the Players page.
- A failed prepare that is retried does not remove anything: the exercise goes on.
- An admin can also delete a single account under **Settings > Users**, except while that player is in a running
  exercise. Their results are saved the same way.
- An admin can delete the accounts of a finished exercise by hand (*Delete the accounts now*).
- Whoever is still signed in with a deleted account is signed out at once.

## Captains
Each team has one captain: the first player added is elected automatically, and an operator can change
it on the Players page ("Make captain"). When the captain leaves the team, the next member takes over;
an empty team has none. While a team plays **Blue**, only its captain can submit answers; the others
see who the captain is. **Red** submissions are open to every member (the per-minute limit still
applies). A team without a valid captain has no restriction.

## Positions and skills
**Positions.** On the Players page each team member can get one position for Red (external or internal
tester) and one for Blue (log analyst or responder). The captain is also the *incident lead*; that is read from
the captain and cannot be chosen. *Fill in positions* spreads them over the team, only where one is missing. After
an earlier exercise it starts with what the player should try next. Positions are a guide: they block nothing
and never change points. Players see theirs on the mission page.

**Who worked on this?** After a correct team flag the submitter is asked who worked on it. The ticks are a suggestion
(for Red the submitter, and whoever's position leads that step) and count once saved. Skipped, only the
submitter is credited, or for Blue only the team. The submitter can change it until the round ends, an operator at any
time in the exercise's report. Without teams nobody is asked, and the submitter is credited.

**Skills.** Flags carry the tasks and skills they train, from the NICE Framework by NIST. Each skill is *shown by
you*, *shown by your team* or, once the exercise is over, *not yet*. Players find theirs under **My skills**,
operators under *Skills* on the Players page and in the report, which also names the skills nobody showed and
the position to try next, with a CSV file. Skills are never named before the step is done, because that would give
it away. Blue's flags carry none yet, so Blue's two jobs say "not measured yet".

Exercises created before this was added have no skills. When accounts are deleted, the report keeps their
positions and skills, but the player's own **My skills** page is gone. Keep the accounts to follow a class over
several exercises.

**Labels for a new scenario.** Add `nice: [T1118, S0656]` and `position: external_tester` to a flag. The codes and
positions the app knows are in [schemas/nice.json](../schemas/nice.json); a test fails on any other. The labels are
copied to the exercise when it is created. Why it works this way: [NICE skills plan](nice-skills-plan.md).

## Between rounds
Finish the round, then press **Reset range** on the Rounds tab (or `POST /api/v2/drills/{id}/range/reset`).
Every machine rolls back to its `clean-baseline` snapshot, boots, and is checked; the drill stays as it
is. The next round cannot start while the reset is running or after it failed. A restart of the server cuts a
reset off: it then counts as failed, so run it again. Starting a round also
requires the earlier ones to be finished.

Reset needs snapshot baselines for every machine. Set `provisioning.auto_baseline: true` in the
scenario and the first prepare builds them (see `scenarios/README.md`). A range cloned
without baselines cannot be reset in place; the reset refuses and names the machines.

## What is not automatic yet
- **Flags are per round, not per team.** Starting a round plants fresh values on the machines (guest
  agent) and saves them; round 1's values stop scoring. Teams that attack the same machine in the same
  round still share its value. Per-team values need one range copy per match.
- **The reset check stops at the network:** after a reset it waits (up to 150 s) for every guest agent
  to report the address the scenario gives that machine, and fails naming the machine otherwise. The
  OPNsense router has no agent and is skipped. It does not test that services answer; do that from
  the Blue workstation before the first round.
- **Blue-team detection points** are awarded by an operator ("Detection" in the points form); nothing
  scores blue automatically from alerts.
- **Windows flag files in older baselines:** baselines built before 2026-12-26 may lack
  `C:\oxblood\flags`. Starting a round writes the files; an exercise without rounds needs the baselines
  rebuilt.
- **Memory:** see the scenario RAM footprints before choosing a scenario for 20 players.
