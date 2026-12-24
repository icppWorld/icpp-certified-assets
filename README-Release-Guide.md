# Making a release

A release is an archive that an app puts into its repository: `src/`, `tools/`, the
version, the release notes and the license. An app pins it by its SHA-256.

## Version numbers

The version is in `version.txt`, without a `v`; the tag is `vX.Y.Z`. Before 1.0.0:

- a new minor version for new features, and for any change that an app must adapt to
- a new patch version when an app can take it without a change

## Steps

1. On a branch `release/vX.Y.Z`, set `version.txt`, and copy
   `docs/release-notes/TEMPLATE.md` to `docs/release-notes/vX.Y.Z.md`. Fill in every
   section from the pull requests since the last release; write "None" where nothing
   changed.
2. Review the branch, and scan all changes since the last release for
   vulnerabilities; for the first release, since the first commit.
3. Open the pull request. Its CI checks the version and the notes, and builds an app
   from the archive. Merge it once the reviews, the scan and the CI are clean.
4. Wait for the CI of the merge commit on `main`, then start the release:

   ```bash
   gh workflow run release.yml -f tag=vX.Y.Z -f commit=<full SHA of the merge commit>
   ```

   The [workflow](.github/workflows/release.yml) refuses a tag that exists or isn't
   the version in `version.txt`, missing notes, and a commit that isn't the head of
   `main` or whose CI there has not passed. When something else was merged after the
   release pull request, its changes need notes and a scan first: go back to step 1.
   Otherwise the workflow packs the archive, tags the commit and publishes.
5. Check what was published:

   ```bash
   gh release download vX.Y.Z --dir <an empty folder>
   ```

   `sha256sum -c *.sha256` in that folder accepts the archive, the description names
   the same hash, and the tag is on the merge commit.
6. Tell the apps that use the library, such as
   [email-canister](https://github.com/onicai/email-canister): the version, the
   SHA-256, and whether it fixes a vulnerability.

## Security vulnerabilities

A flaw in a **released** version that lets someone do what they should not gets a
GitHub security advisory and a CVE, however it was found. A flaw that was never in a
release, and what [SECURITY.md](SECURITY.md) leaves out, get none.

Until the advisory is published, the flaw stays private: no pull request, commit
message, branch name, issue, release note or public comment says what it is or how to
use it. If it becomes public anyway, release the fix and publish the advisory at once.

An AI agent asks the maintainer before each CVE request, each report to another
project, the first public push of a fix, and each publication of an advisory.

1. **Confirm it** on your own machine, not in public CI, and find the first released
   version that has it.
2. **Draft the advisory** under Security > Advisories, with the affected versions, the
   severity, the impact and a workaround if there is one, and request the CVE. Don't
   hold the fix for the answer. A flaw in icpp-pro is reported to
   [icpp-pro](https://github.com/icppWorld/icpp-pro/security) instead.
3. **Fix it in private**, with a regression test. A test shows how to attack, so push
   nothing until the reviews and the scan are clean and the release can follow right
   after the merge. Put the fix on the release branch, so that one pull request has the
   fix and the version. Describe it in neutral words, and put `@coderabbitai ignore` in
   the description when you open it, so that CodeRabbit doesn't describe the flaw.
4. **Release it.** The notes ask every app to update, without saying how the flaw works.
5. **Tell the apps**, and give them the time to release and to upgrade their canisters:
   each has the old code until it is built again.
6. **Publish the advisory** once they did, with the fixed version set, and add its link
   and its CVE to the description of the release.

## If something goes wrong

- A workflow that fails before its last step publishes nothing. When nothing needs a
  change, start it again with the same commit. A fix needs a new release pull request
  for the same version, from step 1: its merge commit is the one to release.
- When the last step fails, look first at what is there: a tag or a draft without its
  files is deleted before the next try.
- A published release is never replaced: apps pin its hash. Say what is wrong at the
  top of its description, and publish a new patch version.
