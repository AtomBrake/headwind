# Security policy

## Report a vulnerability

**Do not use a public issue, discussion or pull request for a vulnerability.** Report it in private:

1. [Open a private security advisory](https://github.com/AtomBrake/headwind/security/advisories/new) on GitHub. You need a GitHub account.
2. Include the data in the list below.

Only you and the maintainer can see the report. If you are not sure that a fault is a vulnerability, report it in private also.

Include this data:

- the version and the release channel (**Settings → Updates**)
- how you run Headwind, for example Docker on Linux behind a Cloudflare Tunnel
- what an attacker can do, and what they need first: no access, the code of a friend, a shared link, the token of a phone, or the login
- the steps to see the fault, or a small script that shows it
- a solution, if you know one.

**Do not send private data.** Remove tokens, passwords, server addresses, names and tracks from logs and screenshots. Do not attach a database or a backup.

## What happens then

One person maintains Headwind, in their free time. Thus there is no fixed time for an answer or a correction, and there is no payment for reports.

1. The maintainer examines the report, and asks questions in the advisory.
2. If the report is correct, the correction goes into a new release.
3. After the release, the maintainer publishes the advisory. It contains your name, if you agree.

Please keep the fault private until the release with the correction is available.

## Supported versions

Only the newest release gets security corrections. The project is in beta, so this is the newest beta (the `:beta` image). There is no stable release yet.

Before you report a fault, update Headwind and make sure that the fault is still there. [Backups, updates and your data](docs/BACKUPS.md) tells you how to update.

## What to test, and where

Test only on your own Headwind, with data that you can lose. [Development](docs/DEVELOPMENT.md) tells you how to run one. Do not test on the public demo, or on the Headwind of a different person.

These are examples of vulnerabilities:

- a page, file or API that gives private data without a login or a correct token
- a friend, a shared link or a live tracking link that shows more than [Privacy and security](docs/PRIVACY-AND-SECURITY.md) describes, for example a point in a privacy zone
- a token that can do more than its purpose
- a file, a feed or a text that runs code, or that changes data without permission
- a secret in a log, a diagnostics file or the copy for troubleshooting.

These are known limits, and not vulnerabilities:

- There is one login, for one person. The person who has it can see and change everything.
- A person who can read the data folder can read the data. The database is not encrypted. Only the saved keys and passwords in it are, and their key is in the same folder.
- Without HTTPS, other people on the network can read the traffic. See [Putting it on the internet safely](docs/REMOTE-ACCESS.md).

For a fault in Garmin Connect, Home Assistant or a different service, tell the owner of that service.

[Privacy and security](docs/PRIVACY-AND-SECURITY.md#security-notes) describes how Headwind protects your data.
