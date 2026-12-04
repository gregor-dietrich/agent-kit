# Mode `security` (GitHub only)

The triage of a GitHub repository's open security items, through
`<base>/references/triage.md`'s stages, with the sources, the questions
and the destinations below in place of that file's PR-bound ones.
Another forge has none of these: say so and stop.

## Sources

All four kinds, each read with `gh api --paginate`:

- **repository advisories**, private vulnerability reports included,
  which arrive in the `triage` state:
  `repos/<owner>/<repo>/security-advisories`, with `state=triage` and
  again with `state=draft`;
- **Dependabot alerts**: `repos/<owner>/<repo>/dependabot/alerts`, with
  `state=open`;
- **code scanning alerts**: `repos/<owner>/<repo>/code-scanning/alerts`,
  with `state=open`;
- **secret scanning alerts**:
  `repos/<owner>/<repo>/secret-scanning/alerts`, with `state=open` and
  `hide_secret=true`.

A kind that is turned off, or that the token may not read, answers with
an error: report it as unread, with the error (SKILL.md, "Rules for
every mode"). The four reads were measured only on a repository with
nothing open, so no alert's shape has been seen: read each one's fields
as they come.

Read the open Dependabot pull requests too
(`gh pr list --author app/dependabot`): an alert that has one already
has its fix route.

## Confidentiality

A repository advisory in `triage` or `draft` describes a vulnerability
that is not public. Until the operator publishes it, nothing public
names or describes it: no issue, branch name, commit message, PR title
or body, or comment. Its fix is made where the operator directs, such
as the advisory's temporary private fork, and every step that leaves
the machine is asked first.

A secret's value is never written anywhere (the report, a scratchpad
file, a commit, a comment), which is why the read passes
`hide_secret=true`. Cite the alert's number and location instead.

## What verification asks

`triage.md`'s Stage 1 applies, under the attacker's stance, with these
as each kind's claims:

- **Dependabot**: does the lockfile resolve the vulnerable version (an
  alert on a dependency the default branch already bumped is stale); is
  the dependency shipped, or used in development or tests only (the
  alert's scope); does this project reach the vulnerable function or
  path (the advisory's affected functions, grepped for); does a fixed
  version exist.
- **code scanning**: does the flagged flow exist in the current code,
  from source to sink, unchecked. The alert is a review finding about
  that code and is refuted against source like one.
- **secret scanning**: is it a live credential, judged from the code,
  its history and the alert's own validity field. A credential found is
  never used to test it, against any service.
- **repository advisory**: is the reported vulnerability real and
  reachable. A reproduction runs only locally, in the scratch directory
  and under the scout's "Hard constraints", never against a deployed
  system.

## What each destination means for an alert

- **fix**: a dependency bump or a code change on its own branch from the
  default branch, landed as `/agent-kit:plan-run` Stage 4 sets out
  (approving the fix is the ask to push it and open its PR), or the open
  Dependabot pull request, reviewed and merged by the operator. For an
  unpublished advisory, only as "Confidentiality" above allows.
- A leaked secret is fixed by revoking or rotating it, which is the
  operator's act outside the repository. Deleting it from the code does
  not unleak it: the history keeps it.
- **drop** and **document**: the alert's forge action is to dismiss or
  resolve it with the reason its kind offers and a comment stating what
  the verification found. That is a forge write, proposed like every
  other. A secret scanning alert is resolved as revoked only once the
  operator confirms the rotation.
- **file**: only for real work, and never with an unpublished advisory's
  details.

The review recommendation (`triage.md`, Stage 4) is about the fix PRs
this run opened, each judged on its own diff.
