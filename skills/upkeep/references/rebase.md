# Mode `rebase`

Rebase a PR's branch onto its freshly fetched base, resolve the
conflicts, verify the result, and force-push it with an explicit lease.
Only an invocation the operator typed, or confirmed when the run
proposed it, is the ask for that one force push of that one branch
(`agent-kit:push-gate`, "How it runs", allows force only on the
operator's ask), and for nothing broader. Under `/agent-kit:next` the
operator's pick is that confirmation; a run that chose the mode itself
confirms before the push.

## Stage 0 — Resolve, fetch, record the lease

- **Target.** A PR number gives the head branch (`<head>`), its base
  branch (`<base-branch>`), the head commit and whether the head lives
  in another repository: the `headRefName`, `baseRefName`, `headRefOid`
  and `isCrossRepository` fields of `gh pr view <N> --json`, or with
  `tea`, the `head`, `base` and `headSha` fields of
  `tea pr <N> --comments -o json` (`head` measured on an open PR, where
  it read the branch name, and on a closed one, where it read
  `refs/pull/<N>/head`: where it is not a branch name, ask).
  `<remote>` is the remote whose URL is the PR's base repository (the
  one SKILL.md's "The target belongs to this checkout" compared). Where
  the head lives in another repository (`isCrossRepository`; with tea,
  `head.repo.full_name` and `base.repo.full_name` of
  `tea api repos/<owner>/<repo>/pulls/<N>` differ, measured on a
  same-repository PR only), stop before fetching anything and say why:
  the push target is another repository, and the gates would run that
  repository's code as the operator. Where `<head>` or `<base-branch>`
  holds anything outside `[A-Za-z0-9._/-]` or starts with `-`, stop and
  ask: both are pasted into shell commands. A branch name gives its open
  PR's base where it has one, else the default branch, and the report
  says which.
  Where it has one, read that PR's head commit and cross-repository field
  as for a PR number; with no open PR, the comparison of `<lease>` with
  the head commit in **Record the lease** is skipped, and the report says
  so.
- **A clean start.** The tree is clean
  (`git status --porcelain --untracked-files=all` prints nothing) and no
  rebase, merge or cherry-pick is in progress; otherwise stop and ask.
  Never stash, commit or discard what is there: it is the operator's.
- **Fetch** both branches with explicit refspecs, under the bounded
  timeout `agent-kit:delegation`, "The policy", sets out:

  ```sh
  git fetch <remote> \
    +refs/heads/<base-branch>:refs/remotes/<remote>/<base-branch> \
    +refs/heads/<head>:refs/remotes/<remote>/<head>
  ```

  A failed or timed-out fetch stops the mode, with no fallback to the
  local ref: a rebase onto a stale base leaves the conflict in place.
- **Record the lease**: print `git rev-parse refs/remotes/<remote>/<head>`
  and write that full hash literally as `<lease>` into every later
  command, as a shell variable does not outlive the tool call that set
  it. It is the remote tip this run read, and the only one its push may
  replace. Where `<lease>` differs from the PR's head commit (Target),
  stop: the fetched branch is not the PR's head, or the head moved
  between the two reads. Record the base tip the same way, as
  `<base-tip>` (`git rev-parse refs/remotes/<remote>/<base-branch>`),
  and use it in every later stage.
- **The local branch.** Where `<head>` does not exist, create it:
  `git switch --no-track -c <head> <lease>`. Otherwise switch to it and
  read `git rev-list --left-right --count <lease>...HEAD`: `0 0` is
  equal; `N 0` trails, so fast-forward with `git merge --ff-only
  <lease>`; `0 N` is ahead and `N M` has diverged, so ask: it holds
  commits the remote lacks, or the remote holds a push this checkout
  never saw. `merge --ff-only` succeeds on an ahead branch, so it is not
  the test.
- **Nothing to do.** Where `git merge-base --is-ancestor <base-tip>
  HEAD` succeeds, the branch already holds its base: report that, and
  that the forge's conflict flag may be stale, and stop without pushing.

## Stage 1 — Ask before rebasing when

The operator confirms before the rebase runs when it may not be the
right operation:

- the local branch was ahead of `<lease>` or diverged from it
  (Stage 0);
- `<head>` is the default branch or a protected one;
- `git rev-list --merges <base-tip>..HEAD` lists merge commits,
  which a plain rebase flattens;
- the branch carries commits another branch already landed, such as a
  stacked branch whose parent was squash- or rebase-merged: a plain
  rebase replays them, `git rebase --onto <base-tip> <parent-tip>`
  is the usual command, and which commit is the parent's tip is a
  judgment;
- the PR's base is not the branch the operator named (asked to rebase
  onto `main`, the PR targets another branch);
- the branch holds commits by an author other than the operator, whose
  copies of them the force push makes stale;
- open PRs have `<head>` as their base (a stack on this branch; read
  them with `gh pr list --base <head> --state open --limit 1000`, a list
  that returns exactly its limit being read as truncated; with `tea` the
  open PRs whose `base` is `<head>`): the rebase leaves them on its old
  commits, so the report names each, with `<lease>` as its
  `<parent-tip>` in the command above.

Before the rebase, say what the push costs beyond the branch: where
the PR carries approvals, the forge may dismiss them as stale, and the
rebase rewrites commits, so their signatures are dropped or re-made.

## Stage 2 — Rebase and resolve

- `git rebase <base-tip>`, never `-i`; `--onto` or
  `--rebase-merges` only as Stage 1 confirmed. Continue with
  `GIT_EDITOR=true git rebase --continue`: after a resolved conflict,
  git otherwise opens an editor and the call hangs.
- Before editing a conflicted file, read what each side meant: the
  base's change (`git log -p <old-base>..<base-tip> -- <file>`,
  `<old-base>` being `git merge-base <lease> <base-tip>`) and the
  replayed commit's (`git show REBASE_HEAD`, its message included). The
  resolution keeps both intents. During a rebase "ours" is the base
  being rebased onto and "theirs" the commit being replayed, the reverse
  of a merge. `-X ours`, `-X theirs` and `git checkout --ours` or
  `--theirs` take one side whole, and are used only where the other side
  is superseded, which the report says.
- A generated file or a lockfile is regenerated from the resolved inputs
  with the project's own command, never merged by hand. Entries both
  sides appended to a list file (`.git-blame-ignore-revs` among them)
  are kept from both.
- Git drops on its own a commit the base already carries. A commit that
  a resolution leaves empty stops the rebase: `git rebase --skip` would
  delete it from the PR, so it runs only once the operator confirms.
- A conflict whose resolution is a design choice (both sides changed the
  same behaviour in ways that cannot both hold) stops the mode and goes
  to the operator with both sides. `git rebase --abort` returns the
  branch to where that rebase started, where the
  operator says so.

## Stage 3 — Verify the rebase

- `git range-diff --no-abbrev --creation-factor=100 <base-tip>
  <lease> HEAD` pairs every old commit with its rewrite, by full hash.
  The raised factor pairs a commit whose resolution rewrote much of its
  diff, which the default lists as an unrelated `<` and `>` (measured on
  git 2.47, for a file both sides added). `=` is a commit replayed
  unchanged; `!` is one whose diff changed, and that change is accepted
  only where a resolution or context the base moved explains it. An old
  commit without a partner is one git dropped as already in the base:
  name the base commit that carries it. Anything else, a pair whose
  subjects differ, a change nothing explains, a commit gone missing or
  a new commit without a partner, is asked about before the push.
- A conflict git cannot see (the base renamed something the branch
  calls, a test the base added fails on the branch's code) surfaces in
  the push gate below. Find its cause as `agent-kit:debugging` sets out.
  A mechanical fix, such as following the base's rename, goes into the
  commit that broke: a `git commit --fixup=<commit>`, folded with
  `git rebase --autosquash <base-tip>` (adding `--rebase-merges` where
  Stage 2 used it), which folds it without `-i` from git 2.44 on (its
  release notes; measured on 2.47): on an older git, ask instead of
  folding. Where the commit that broke is one a `.git-blame-ignore-revs`
  entry lists, ask instead of folding into it. A fix more than mechanical
  is asked about. After any fold, `git log --format=%s <base-tip>..HEAD`
  holds no subject starting `fixup!`, else stop. A fold rewrites that
  commit and every one after it, so it sends the run back to this stage
  and Stage 4 before the push.

## Stage 4 — `.git-blame-ignore-revs`

Only where the branch changes that file, or the file
`git config blame.ignoreRevsFile` names:

- The entries the branch adds are the `+` lines of
  `git diff <base-tip> HEAD -- <file>`. Each that names a commit of
  the old branch (`git rev-list <base-tip>..<lease>`) names a
  commit the push removes: replace it with its rewrite's full hash from
  the Stage 3 pairs, keeping the line's comment. An entry naming an old
  commit git dropped as already in the base takes the base commit
  Stage 3 named as its replacement. An entry that names anything else
  stays only where it passes the final check below, and the report
  lists it; one that fails is asked about. Never fold a fix into a
  commit an entry lists: that rewrites the listed commit itself.
- The edit lands in the commit that added the entries, so that this
  commit descends from every commit it lists:
  `git commit --amend --no-edit` where that commit is HEAD, otherwise a
  `--fixup` commit folded as in Stage 3.
  Folding rewrites that commit and its descendants only, never the
  listed commits before it.
- Right before the push, every entry the branch adds is a full hash
  (`git rev-parse --verify <hash>^{commit}` prints it back unchanged)
  and passes `git merge-base --is-ancestor <hash> HEAD`; a failure stops
  the push. The first check is not redundant: the second also passes an
  abbreviated hash, and `git blame` refuses a file holding one
  (`invalid object name`, measured on git 2.47).
- The entries survive only a merge commit: a squash or rebase merge
  rewrites or discards their commits. Where the PR description does not
  say to merge with a merge commit, propose that line, rebuilt from the
  body as the tracker holds it now and keeping every part
  (`/agent-kit:plan-run` Stage 4).

## Stage 5 — Gate and push

- The push gate runs on the rebased tip, as `agent-kit:push-gate` sets
  out: a clean tree, through the push hook, never `--no-verify`.
- Push with the lease spelled out:

  ```sh
  git push --force-with-lease=refs/heads/<head>:<lease> \
    <remote> HEAD:refs/heads/<head>
  ```

  Never the bare `--force-with-lease`: it compares against the
  remote-tracking ref, which any fetch moves (an editor's background
  fetch, another tool), and then overwrites a push this run never read.
  Measured on git 2.47: after another clone pushed and a fetch ran, the
  bare form replaced that push, and the spelled-out lease was rejected
  as `stale info`.
- A rejected push stops: report git's reason as printed (`stale info`
  means the remote moved after Stage 0). Never retry with a new
  lease, with `--force` or with `--no-verify`.
- Check that `git ls-remote <remote> refs/heads/<head>` prints HEAD,
  under the same bounded timeout as the fetch.
- A PR description that cites a hash the push rewrote is listed in the
  report, with its edit proposed (SKILL.md, "Rules for every mode"),
  rebuilt from the body as the tracker holds it now and keeping every
  part (`/agent-kit:plan-run` Stage 4).

## Report

Open with the old and the new tip (`<lease>` and HEAD) and the base
commit the branch now sits on. Then each conflict (the file, what each
side meant, the resolution, any side taken whole and why), the
range-diff verdict, the blame-ignore entries replaced, the push gate's
report (`agent-kit:push-gate`, "The report") and the push. After the
push, everything the stages above send to the report (the base a branch
name resolved to, the entries that stay, the stacked PRs), the cost
report (SKILL.md, "Dispatch policy"), then the proposals still pending
last.
Nothing in it suggests a review bot's re-run.
