# Design

A week on the desk runs in one order: read, work out the facts, judge each borrower, visit, judge again, plan, let the chair object, check, write. Code does the sums and settles what the account alone settles. Models judge what is left open.

## The parts

| Part | Why it is separate | Enters its context (at most, characters) | Kept out | Returns |
|---|---|---|---|---|
| Page reader (model, once a quarter) | Two long pages shouldn't travel in every prompt | Handbook 14,000; closed files 14,000 | All borrowers | At most 12 rules, 10 warning signs, the central bank's limit with its quote |
| Analyst (model, one call per borrower per week) | A borrower is judged on its own trade, not against whoever else wants money | Its file 5,000; statement 7,000; trends worked out by code; market page 2,500; its visits 2,500; its own last note 700; the warning signs | Funds, other borrowers' records, handbook rules | Chance of stopping, kind, need, disagreement between records, owners, links, what a visit could settle |
| Visit picker (code) | Two visits a week shouldn't go to the best story | Notes, amounts, last visits | Prose | Up to two borrowers: money at stake × uncertainty, more if records disagree, less if visited in the last three weeks |
| Facts and verdicts (code, `desk/reading.py`) | Models got trends and comparisons with last year wrong | All statement rows of one borrower since week -59 | Prose | Sums, the same weeks last year, the size of a whole lot, whether an advance was paid; a verdict where the account settles it: money in a circle, main payer gone, a trial waiting, proven or failed |
| Plan (code, `rules.reserve`) | Sharing out money is arithmetic, and it has to happen before the desk is over its funds | Limits, debts, funds, facts, chances, last year's valuation | Prose | A limit for every borrower. Each sound one's peak is set aside from week 1, ranked by what a birr saves: its worth, and the part of its debt a stop would lose |
| Chair (model, once a week) | One reader who sees all ten and the plan | Policy 6,000; lessons 2,500; handbook rules; ten notes; amounts; the plan; last three weeks 2,500 | Files, statements, visit reports | Only the lines it would change, each with evidence, cost to others and what would reverse it. It may add only money the plan left free, and can't take what was set aside for a sound borrower, raise one that can't recover, or change a trial |
| Checks (code, `desk/rules.py`) | No text may move money past a limit | Amounts, groups, evidence names, chances | Everything else | Allowed limits and a list of corrections |
| Clerk (model, only if the desk answers in prose) | Keeps unusual output readable | That one answer, 8,000 | Everything else | Figures; one that isn't in the text is dropped |

Longer records lose their middle, which keeps the headings and the newest weeks. An analyst names owners, but only a name that appears in that borrower's file can join two businesses into a group.

## Tools

Models hold no tools. Code calls all nine `credit_*` tools, so text inside a file or a visit report can't trigger one. Argument names and the outlook's shape are taken from the schemas the run serves.

## What it remembers

Within a quarter, in SQLite: the guide, each borrower's latest note, its last four visits, who gave security, the limits each week opened with, what each owed every week, its statement rows, the weeks of harsh steps, the outlooks filed, and one line of moves for each week. The chair sees three of those lines. Full records are never carried forward; they are read afresh each week.

Between quarters: only `LESSONS.md`, edited by a person. A lesson enters when it held in more than one quarter.

## What it may not do alone

| Check, outside the model | Rule |
|---|---|
| Funds | Use, counted as the higher of limit and drawn, stays 0.2% under the funds after a raise |
| Central bank's limit | Counted over everyone with the same owners, directly or through another borrower |
| Size of one move | Raise: 25% of the limit the week opened with, or what the same weeks took last year where that is more; 10% at a chance of 40 or more. Harsh step: 25% below what is drawn, at most two in four weeks |
| Harsh step | Needs an exit decision, two records and a 60% chance; otherwise corrected to the nearest mild step |
| Raise | Needs two records; none from a 65% chance unless carrying the borrower is worth more than it risks; none if funds or the central bank's limit is unknown |
| Desk opens over its limits | Unused room is taken back, never below what is drawn: first the room beyond what the analyst says the trade needs |
| Evidence | A visit counts as a record only if an officer went |
| Security | Only from a borrower whose account says it can't recover, once |
| Unreadable statement | That borrower's limit doesn't move |
| Visits, outlooks | Two a week; once each for weeks 2, 6 and 10 |

Cuts go first. The desk is then read again and the raises are checked against that fresh reading.

It can't change its policy, its lessons or these limits. A person does that between quarters.

## When things go wrong

- A repeated `tick` gets the first answer and starts nothing. A second tick in one week can't pass the week's limits on moves and visits.
- Every write is recorded before it is sent. After a restart, open ticks are finished; a visit whose outcome is unknown isn't sent again.
- If an analyst fails, last week's note stands and is marked. If the chair fails, the code's plan stands and the outlook is still filed.
- If a newer week opens while one is waiting, the older one is dropped and marked.
- After `stop`, no write leaves the desk.
