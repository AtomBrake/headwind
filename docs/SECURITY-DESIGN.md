# Security design

[← Headwind](../README.md)

This page is for people who change the code. It records the decisions that [OWASP ASVS 5.0](https://github.com/OWASP/ASVS/tree/v5.0.0/5.0) asks a project to write down. [Privacy and security](PRIVACY-AND-SECURITY.md#security-notes) tells users what Headwind does. If you change something on this page, correct the page in the same change.

## Ways in

| Who | What they send | What it opens | Code |
|---|---|---|---|
| The owner, in a browser | The session cookie | Everything | `services/sessions.py`, `routes/login.py` |
| A phone or a Watch | A device token, as `Authorization: Bearer` | `/api/v1` | `services/device_auth.py` |
| The Headwind of a friend | A feed token, in `X-Feed-Token` | The data that the owner selected for that friend | `services/feed_tokens.py` |
| A backup script | A backup token, as `Authorization: Bearer` | `/api/backup` | `services/backup_tokens.py` |
| A script that uploads activities | `RIDE_UPLOAD_TOKEN`, in `X-Upload-Token` | `POST /import/api/upload-ride` | `routes/import_rides.py` |
| A person with a link | The link | One route, activity or live track | `services/share_links.py`, `services/live_share.py` |

## Sign-in and sessions

- A session is a row in `WebSession`. The cookie contains a random id of 256 bits, and the row contains its SHA-256 hash.
- A session ends 30 days after its last use, and 90 days after the sign-in. These values are long, because one person uses Headwind on their own devices.
- Each sign-in and each new password makes a new id. The number of sessions has no limit. Settings shows them, and the owner can end them.
- A restore keeps the sessions of the server, not those of the backup.
- `sessions.reauth` asks for the password again before an action that gives lasting access. One password is sufficient for 10 minutes.
- The limits on sign-in are in `services/signin_limit.py`. A signed cookie marks a browser that signed in before. It does not replace the password.
- The second step is TOTP (RFC 6238). A code works one time. After 10 incorrect codes in one hour, the second step closes for one hour.
- A new `APP_PASSWORD` in the environment replaces the saved login and turns off the second step. A person who can change it already controls the server.

## Cookies and headers

- Through HTTPS, the cookies are `Secure` and have the prefix `__Host-`. Through plain HTTP they cannot have these, because a browser refuses them. Plain HTTP must work, because many people use Headwind only on their home network.
- `Strict-Transport-Security` applies for one year, without `includeSubDomains`. The domain is that of the user, who can have other services on it.
- `img-src` permits all `https:` addresses, because the map tiles come from many hosts. `style-src` permits inline styles. `script-src` permits only the files of Headwind.
- Pages for a signed-in browser get `Cache-Control: no-store`, if the page sets no other value. Files with their own value become `private`.

## Cryptography

| Purpose | Method | Where the key is |
|---|---|---|
| The login password | scrypt with a salt (Werkzeug) | No key. The hash is in `.admin_login`. |
| The signature of the cookies | HMAC (itsdangerous, Flask) | `SECRET_KEY`, or `.secret_key` in the data folder |
| Secrets in the database, the Garmin sign-in and the TOTP secret | Fernet: AES-128-CBC with HMAC-SHA-256 | `.secrets_key` in the data folder |
| Device, feed and backup tokens, share links, sessions and recovery codes | SHA-256 of a random value | No key. A slow hash is not necessary, because no person selects these values. |
| Codes from an authenticator app | HMAC-SHA-1, which RFC 6238 and the apps use | The TOTP secret |
| The list of common passwords | The first 6 bytes of SHA-256 | No key. The list is public. |

- All random values come from `secrets`.
- To replace `SECRET_KEY`, change it and restart Headwind. All browsers must then sign in again.
- If you delete `.secrets_key`, Headwind makes a new one. You must then enter the saved keys and passwords again.
- No method here depends on RSA or elliptic curves, except TLS, which the reverse proxy and the libraries do.

## The security log

`services/security_log.py` writes one line for each of these events, with the address that it came from. Do not write a password, a code or a token to the log.

- a sign-in, a failed sign-in, a sign-out, and browsers that the owner signed out
- a changed login, the second step turned on or off, and new recovery codes
- a refused password for a protected action
- a phone, a backup token or a friend code that the owner made or revoked, and a backup with the secrets key
- a refused token, and a request that came from a different site.

The log files are in the data folder (`LOG_DIR`), and Headwind keeps 6 files of 5 MB. `services/logs.py` removes known secrets from each line. To keep a copy on a different machine, set `LOG_FORMAT=json` and collect the console output.

## Addresses that other people choose

- `services/addresses.py` decides if an address is public. `services/event_page.py` uses it for the website of an event.
- `services/peer_http.py` uses it for an address that another Headwind sends (`Friend.publicOnly`). It connects to the address that it examined, and thus a second DNS answer has no effect.
- An address that the owner types can be private, because the Headwind of a friend, Home Assistant or Ollama can be on the same network.

## Text from AI

- The reply of a model is text, not HTML or a command. `services/ai.py` gives it to code that examines each value.
- A model has no tools, and cannot read or change data by itself.
- Text from a website or a friend can try to give instructions to the model. Thus the reply must never make a decision about access.
- `services/ai_budget.py` counts the requests to paid providers, and stops at the daily limit.

## Libraries with a known vulnerability

CI runs `pip-audit` at each push. Dependabot looks for new versions each week. The time starts when a corrected version is available:

| Severity | Correct it in |
|---|---|
| Critical or high, in code that Headwind uses | 7 days, with a new release |
| All others | 30 days, or the next release |

If no correction exists, find out if Headwind uses the code. Write the result and a date beside the exception in `.github/workflows/tests.yml`. Update the other libraries a minimum of one time each 90 days.

Each image in the registry has an SBOM. To read it:

```bash
docker buildx imagetools inspect ghcr.io/atombrake/headwind:beta --format '{{ json .SBOM }}'
```
