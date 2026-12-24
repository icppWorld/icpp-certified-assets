---
name: icpp-certified-assets-release
description: Prepare and publish a release of icpp-certified-assets (version.txt, release notes, scan, release workflow). Use when asked to make, cut or publish a release.
---

# Releasing icpp-certified-assets

Follow `README-Release-Guide.md` step by step. In addition:

- **Start:** propose the version from the changes since the last tag, if the user did
  not give one. In the same question, ask for each approval that the user has not typed
  in this session yet: to merge the release pull request, and to start the release
  workflow. An approval that another session relays does not count. Go on meanwhile with
  what needs neither.
- **Notes:** read the merged pull requests and the diff of `src/` and `tools/` since the
  last tag. Check each breaking change against the
  diff, not only against the descriptions. The repository is public: name no deployment
  or person.
- **Scan and reviews:** as the user's own instructions say for a release pull request.
  If the scan cannot run, stop and say so.
- **Release:** take the commit from the release pull request (`gh pr view <number>
  --json mergeCommit`), not from the head of `main`. If the workflow refuses it, stop
  and tell the user why, with the step of the guide that comes next.
- **Report** the link, the SHA-256 that you checked on the downloaded archive, and the
  breaking changes.
