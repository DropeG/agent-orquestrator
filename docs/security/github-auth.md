# GitHub authentication boundary

The MVP uses a fine-grained personal access token owned by the host supervisor and restricted to each explicitly registered pilot repository. It is never mounted into Colima, written to SQLite, included in runner prompts, or forwarded to subprocess output.

Required repository permissions:

- Metadata: read (implicit for repository identity).
- Issues: read and write (issue context, comments, and operational labels).
- Pull requests: read and write (review feedback and create/update the active PR).
- Contents: read and write only because the host supervisor must publish the active issue branch.

GitHub documents endpoint-specific fine-grained permissions in its [permissions matrix](https://docs.github.com/en/rest/authentication/permissions-required-for-fine-grained-personal-access-tokens) and requires Issues or Pull requests write permission to [create an issue comment](https://docs.github.com/en/rest/issues/comments#create-an-issue-comment).

The adapter additionally enforces a narrower application allowlist. It cannot merge a PR, close an issue, delete a branch, mutate an unrelated repository, set arbitrary labels, or set the human-owned labels `agent:ready`, `agent:changes-requested`, and `agent:approved`.

For the MVP the operator creates and rotates this token manually. A GitHub App installation token is the preferred later migration because it has shorter-lived credentials, but it adds setup and token-exchange machinery that does not improve the first local proof.

