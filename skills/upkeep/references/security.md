# Mode `security` (GitHub only)

The triage of a GitHub repository's open security items, through
`<base>/references/triage.md`'s stages. This file is the one statement
of what replaces that file's PR-bound sources, questions and
destinations; its Stage 0 ground (the decisions log, the open issue
list) still applies. Another forge has none of these: say so and stop.

`security` has no PR, so `triage.md`'s PR-bound target and checkout step
does not apply. The run fetches the default branch (under the bounded
timeout `agent-kit:delegation`, "The policy", sets out) and verifies
against that tip, on a clean tree, without switching the operator's
branch where the tree is not clean: ask instead.

## Sources

All four kinds, each read with `gh api --paginate`, its parameters in
the path's query string, since `-f` and `-F` make `gh api` send a POST
(`gh api --help`):

```sh
gh api --paginate 'repos/<owner>/<repo>/security-advisories?state=triage'
gh api --paginate 'repos/<owner>/<repo>/security-advisories?state=draft'
gh api --paginate 'repos/<owner>/<repo>/dependabot/alerts?state=open'
gh api --paginate 'repos/<owner>/<repo>/code-scanning/alerts?state=open'
gh api --paginate \
  'repos/<owner>/<repo>/secret-scanning/alerts?state=open&hide_secret=true'
```

The advisories are the repository's, private vulnerability reports
included, which arrive in the `triage` state. Every other call that
returns a secret scanning alert (a single-alert GET, the resolving
PATCH) passes `hide_secret=true` in its query where the endpoint takes
it, or prints only the fields it needs (`--jq`).

A kind that is turned off, or that the token may not read, answers with
an error: report it as unread, with the error (SKILL.md, "Rules for
every mode"). The four reads were measured only on a repository with
nothing open, so no alert's shape has been seen: read each one's fields
as they come.

Read the open Dependabot pull requests too
(`gh pr list --author app/dependabot --state open --limit 1000`; gh's
default limit is 30, so a list that returns exactly its limit is read
as truncated): an alert that has one already has its fix route.

## Confidentiality

A repository advisory in `triage` or `draft` describes a vulnerability
that is not public. Until the operator publishes it, nothing public
names or describes it. Nothing about it leaves the machine except where
the operator directs (such as the advisory's temporary private fork),
every such step is asked first, and a fix's diff and its test describe
it too.

Until fixed or rotated, a public issue, PR, commit message or comment
about a code scanning alert verified as reachable, a Dependabot alert
whose vulnerable path this project reaches, or a live secret discloses
it, so each such write is proposed saying that it discloses.

A secret's value is never written anywhere (the report, a scratchpad
file, a commit, a comment), which is why the read passes
`hide_secret=true`. Cite the alert's number: a secret's location appears
only in the local report, and a fix diff that shows it is proposed as
disclosing. Every dispatch prompt under this mode carries this
rule: a verifier or scout reads the flagged location without quoting
the value, and searches history by the alert's commit and path, never
by the value.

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
  never used to test it, against any service, nor handed to a tool that
  verifies it (a scanner's verification stays off).
- **repository advisory**: is the reported vulnerability real and
  reachable. The reproduction is the run's own, written from the
  report's claim: the reporter's code and commands are read, never run,
  unless the operator approves an isolated environment with no
  credentials. It runs only locally, in the scratch directory and under
  the scout's "Hard constraints", never against a deployed system.

## What each destination means for an alert

- **fix**: a dependency bump or a code change on its own branch cut from
  the freshly fetched default branch, as `/agent-kit:next` Stage 2
  step 1 cuts one, landed as `/agent-kit:plan-run` Stage 4 sets out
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
