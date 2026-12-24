---
name: record-decision
description: Record in this repository what the operator decided of a filament's data sheet or status, as a pull request - whether a sheet covers a filament (decisions/), another sheet for it (targets/), or that it is discontinued (discontinued.json). Use after an investigation, when the operator has decided and asks for it to be recorded.
---

# Record a decision

The operator decides; this writes it down with its evidence, for the next collect to follow. What settles a sheet is
in the README ([Decided by hand](../../../README.md#reading-sheets)) and in
[investigate-issue](../investigate-issue/SKILL.md). If nothing was decided yet, do that first.

## Which file

| Decided | File | An entry holds |
|---|---|---|
| A sheet covers a filament, or does not | `decisions/<brand>.json` | `filament`, `name`, `url`, `sha256`, `covers`, `why`, `evidence`; `column` for a sheet with one per product |
| The maker has the right sheet at another address | `targets/<brand>.json` | `filament`, `url`, `found_on`; `named` when the sheet's title is not the filament's name but the maker's page gives it |
| The maker no longer has the filament | `discontinued.json` | `filament`, `brand`, `name`, `why`, `evidence`, `seen` |

`<brand>` is the brand's name in lower case with hyphens. The files beside it show the form.

## Steps

1. **Branch** off `origin/main`.
2. **Write the entries.** `why` says in a sentence or two what settles it, and says "inferred" where the maker does
   not say it. Each piece of `evidence` is the page's or sheet's own words, copied exactly, with the address. The
   filament's id, and the sheet's `sha256` as it is now, come from:

   ```sh
   uv run python .agents/skills/investigate-issue/scripts/facts.py page <sheet url> --for <filament id>
   ```

   A sheet fetched now may differ from the one investigated. If its `sha256` has changed, read it again before deciding.
3. **Check** that every quote is on its page today, and every sheet is still the one decided on:

   ```sh
   uv run python .agents/skills/record-decision/scripts/evidence.py decisions/<brand>.json [<filament id> ...]
   ```

   "Not found" may be a page that shows its words only in a browser. Open it and look before you change a quote, and
   say in the pull request that you did.
4. **See what it does.** For a sheet that covers, run the command of step 2 again: it shows each value that would be
   published. Compare the settings with the maker's page. If they disagree, tell the operator before going on.
5. **Look for the same case** in the maker's other filaments. Name them to the operator; add only what they decided.
6. **Test**, commit those files alone, and open a pull request. Never edit `catalog.db` or `ERRATA.md`. Its
   description gives each filament, what was decided and on what evidence, and what was left open and why. Mention
   the issue without "closes": triage closes it once a collect has followed the decision, and would reopen it before.
7. **Complete the record**: put the decision and the pull request in the investigation's comment on the issue, as
   investigate-issue says.

After the merge, the next scheduled collect follows it. Do not start one. When its pull request has merged, and the
operator asks, check that the filament has what step 4 showed.

A wrong link or value the Open Filament Database has too is a second step:
[contribute-upstream](../contribute-upstream/SKILL.md), if the operator asks for it.
