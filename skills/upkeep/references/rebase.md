# Mode `rebase`

Rebase a PR's branch onto its freshly fetched base, resolve the
conflicts, verify the result, and force-push it with an explicit lease.
Invoking the mode is the operator's ask for that one force push of that
one branch (`agent-kit:push-gate`, "How it runs", allows force only on
the operator's ask), and for nothing broader.

## Stage 0 — Resolve, fetch, record the lease

- **Target.** A PR number gives the head branch, its base, and whether
  the head lives in another repository: the `headRefName`,
  `baseRefName`, `isCrossRepository` and `maintainerCanModify` fields of
  `gh pr view <N> --json`, or with `tea`, the `head`, `base` and
  `headSha` fields of `tea pr <N> --comments -o json` (measured on a
  closed PR only, whose `head` read `refs/pull/<N>/head`: where it is
  not a branch name, ask). A branch name gives its open PR's base where
  it has one, else the default branch, and the report says which.
- **A clean start.** The tree is clean
  (`git status --porcelain --untracked-files=all` prints nothing) and no
  rebase, merge or cherry-pick is in progress; otherwise stop and ask.
  Never stash, commit or discard what is there: it is the operator's.
- **Fetch** both branches, `git fetch <remote> <base> <head>`, under the
  bounded timeout `agent-kit:delegation`, "The policy", sets out. A
  failed or timed-out fetch stops the mode, with no fallback to the
  local ref: a lease read from a stale ref protects nothing, and a
  rebase onto a stale base leaves the conflict in place.
- **Record the lease**, `lease=$(git rev-parse <remote>/<head>)`: the
  remote tip this run read, and the only one its push may replace.
- **The local branch.** Switch to `<head>`, creating it at `<lease>`
  where it does not exist. Where it trails `<lease>`, fast-forward it
  (`git merge --ff-only <lease>`). Where it is ahead of `<lease>` or has
  diverged from it, ask: it holds commits the remote lacks, or the
  remote holds a push this checkout never saw.
- **Nothing to do.** Where `git merge-base --is-ancestor <remote>/<base>
  HEAD` succeeds, the branch already holds its base: report that, and
  that the forge's conflict flag may be stale, and stop without pushing.

## Stage 1 — Ask before rebasing when

The operator confirms before the rebase runs when it may not be the
right operation:

- the local branch was ahead of `<lease>` or diverged from it
  (Stage 0);
- the head lives in another repository (`isCrossRepository`): the push
  goes there and needs its permission;
- `git rev-list --merges <remote>/<base>..HEAD` lists merge commits,
  which a plain rebase flattens;
- the branch carries commits another branch already landed, such as a
  stacked branch whose parent was squash- or rebase-merged: a plain
  rebase replays them, `git rebase --onto <remote>/<base> <parent-tip>`
  is the usual command, and which commit is the parent's tip is a
  judgment;
- the PR's base is not the branch the operator named (asked to rebase
  onto `main`, the PR targets another branch);
- the branch holds commits by an author other than the operator, whose
  copies of them the force push makes stale.

With the stage plan, say what the push costs beyond the branch: where
the PR carries approvals, the forge may dismiss them as stale.

## Stage 2 — Rebase and resolve

- `git rebase <remote>/<base>`, never `-i`; `--onto` or
  `--rebase-merges` only as Stage 1 confirmed. Continue with
  `GIT_EDITOR=true git rebase --continue`: after a resolved conflict,
  git otherwise opens an editor and the call hangs.
- Before editing a conflicted file, read what each side meant: the
  base's change (`git log -p <old-base>..<remote>/<base> -- <file>`,
  `<old-base>` being `git merge-base <lease> <remote>/<base>`) and the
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
  branch to `<lease>` where the operator says so.

## Stage 3 — Verify the rebase

- `git range-diff --no-abbrev --creation-factor=100 <remote>/<base>
  <lease> HEAD` pairs every old commit with its rewrite, by full hash.
  The raised factor pairs a commit whose resolution rewrote much of its
  diff, which the default lists as an unrelated `<` and `>` (measured on
  git 2.47, for a file both sides added). `=` is a commit replayed
  unchanged; `!` is one whose diff changed, and that change is accepted
  only where a resolution or context the base moved explains it. An old
  commit without a partner is one git dropped as already in the base:
  name the base commit that carries it. Anything else, a pair whose
  subjects differ, a change nothing explains or a commit gone missing,
  is asked about before the push.
- A conflict git cannot see (the base renamed something the branch
  calls, a test the base added fails on the branch's code) surfaces in
  the push gate below. Find its cause as `agent-kit:debugging` sets out.
  A mechanical fix, such as following the base's rename, goes into the
  commit that broke: a `git commit --fixup=<commit>`, folded with
  `git rebase --autosquash <remote>/<base>`, which folds it without
  `-i` on git 2.47, where this was measured. Anything more is asked
  about. A fold rewrites that commit and every one after it, so it
  sends the run back to this stage and Stage 4 before the push.

## Stage 4 — `.git-blame-ignore-revs`

Only where the branch changes that file, or the file
`git config blame.ignoreRevsFile` names:

- The entries the branch adds are the `+` lines of
  `git diff <remote>/<base> HEAD -- <file>`. Each that names a commit of
  the old branch (`git rev-list <remote>/<base>..<lease>`) names a
  commit the push removes: replace it with its rewrite's full hash from
  the Stage 3 pairs, keeping the line's comment. An entry that names
  anything else stays, and the report lists it.
- The edit lands in the commit that added the entries, so that this
  commit descends from every commit it lists: `git commit --amend` where
  that commit is HEAD, otherwise a `--fixup` commit folded as in Stage 3.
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
  say to merge with a merge commit, propose that line.

## Stage 5 — Gate and push

- The push gate runs on the rebased tip, as `agent-kit:push-gate` sets
  out: a clean tree, through the push hook, never `--no-verify`.
- Push with the lease spelled out:

  ```sh
  git push --force-with-lease=refs/heads/<head>:<lease> <remote> HEAD:refs/heads/<head>
  ```

  Never the bare `--force-with-lease`: it compares against the
  remote-tracking ref, which any fetch moves (an editor's background
  fetch, another tool), and then overwrites a push this run never read.
  Measured on git 2.47: after another clone pushed and a fetch ran, the
  bare form replaced that push, and the spelled-out lease was rejected
  as `stale info`.
- A rejected push means the remote moved after Stage 0: stop and report
  it. Never retry with a new lease, with `--force` or with
  `--no-verify`.
- Check that `git ls-remote <remote> refs/heads/<head>` prints HEAD.
- A PR description that cites a hash the push rewrote is listed in the
  report, with its edit proposed (SKILL.md, "Rules for every mode").

## Report

Open with the old and the new tip (`<lease>` and HEAD) and the base
commit the branch now sits on. Then each conflict (the file, what each
side meant, the resolution, any side taken whole and why), the
range-diff verdict, the blame-ignore entries replaced, the push gate's
report (`agent-kit:push-gate`, "The report") and the push. Nothing in it
suggests a review bot's re-run.
