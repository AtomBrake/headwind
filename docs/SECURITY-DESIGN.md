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
- A restore keeps the sessions of the server, not those of the backup. If the backup came from the same server, the restore also keeps its phones, friend codes, share links and live links (`backup._carry_access`). Thus access that the owner revoked does not come back. On a new server, those of the backup are in use.
- `sessions.reauth` asks for the password again before an action that gives lasting access. One password is sufficient for 10 minutes.
- A restore also asks for the password, because a backup contains a sign-in.
- The limits on sign-in are in `services/signin_limit.py`. A signed cookie marks a browser that signed in before. It does not replace the password.
- The second step is TOTP (RFC 6238). A code works one time. After 10 incorrect codes in one hour, the second step closes for one hour.
- A new `APP_PASSWORD` in the environment replaces the saved login and turns off the second step. A person who can change it already controls the server.

## Cookies and headers

- Through HTTPS, the cookies are `Secure` and have the prefix `__Host-`. Through plain HTTP they cannot have these, because a browser refuses them. Plain HTTP must work, because many people use Headwind only on their home network.
- `Strict-Transport-Security` applies for one year, without `includeSubDomains`. The domain is that of the user, who can have other services on it.
- `img-src` permits all `https:` addresses, because the map tiles come from many hosts. `style-src` permits inline styles. `script-src` permits only the files of Headwind.
- Pages for a signed-in browser get `Cache-Control: no-store`, if the page sets no other value. Files with their own value become `private`.
- An answer to a friend's Headwind that depends on its token is `no-store`. A cache between the two does not know the token.

## Cryptography

| Purpose | Method | Where the key is |
|---|---|---|
| The login password | scrypt with a salt (Werkzeug) | No key. The hash is in `.admin_login`. |
| The signature of the cookies | HMAC (itsdangerous, Flask) | `SECRET_KEY`, or `.secret_key` in the data folder |
| Secrets in the database, the Garmin sign-in and the TOTP secret | Fernet: AES-128-CBC with HMAC-SHA-256 | `.secrets_key` in the data folder |
| Device, feed and backup tokens, share links, sessions and recovery codes | SHA-256 of a random value | No key. A slow hash is not necessary, because no person selects these values. |
| Codes from an authenticator app | HMAC-SHA-1, which RFC 6238 and the apps use | The TOTP secret |
| The token of a phone that paired with a code, and a feed token from a one-time friend code | HMAC-SHA-256 of the code | The claim: a random value that only the phone, or the Headwind of the friend, has |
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
- a phone that asks to pair, and one that the owner allowed or refused
- a phone, a backup token or a friend code that the owner made or revoked, a backup with the secrets key, and a restore
- a refused token, and a request that came from a different site.

The log files are in the data folder (`LOG_DIR`), and Headwind keeps 6 files of 5 MB. `services/logs.py` removes known secrets from each line, and the diagnostics file removes them again from older log files. Any person can send a request with any address. Thus `logs.asked` cuts the address, and replaces its line breaks. To keep a copy on a different machine, set `LOG_FORMAT=json` and collect the console output.

## Addresses that other people choose

- `services/addresses.py` decides if an address is public. `services/event_page.py` uses it for the website of an event.
- `services/peer_http.py` uses it for an address that another Headwind sends (`Friend.publicOnly`). It connects to the address that it examined, and thus a second DNS answer has no effect.
- An address that the owner types can be private, because the Headwind of a friend, Home Assistant or Ollama can be on the same network.

## Data from a friend, a backup or a file

Do not trust these three. A friend can have a changed Headwind, and a backup or a file can come from a different person.

- `streams.clean` examines the streams of a friend, and `_shared_value` in `routes/friends.py` examines each other value. All pages and background jobs read streams without a check, so a bad value must not get into the database.
- A calculation that goes along a track in steps needs a limit on the distance, for example `MAX_TRACK_M` in `services/elevation.py`. One wrong point can make a track of millions of kilometres.
- A comparison of many tracks or segments needs a limit on the work (`segments.match_segment_efforts`, `segment_sources.crowded`).
- `services/peer_http.py` cuts a connection to a friend when its total time is over. A time limit for each read is not sufficient. One sync has limits on its time, its number of activities and the free space on the disk.
- Get files from a friend before you start to write to the database, and not during the write.
- Only the friend from whom a challenge came can change it. The field `own` in a line is only what the sender says.
- A friend who passes on a link request could answer it as the other person. The token that they passed on never reads data, and an answer from their own address is refused. They could still use a different address. The owner sees the address on the Friends page.
- A backup is a database, and a database can contain code. `backup._only_our_code` removes each trigger and view that Headwind does not make.
- A file name from the database must not go out of its folder. Compare it with `os.path.basename` before you delete or read the file.
- In a regular expression for data from other people, each part must read the text only one time. Do not put two repeated parts that match the same characters adjacent to each other.

A friend code from a phone has the number of that phone (`FeedToken.deviceId`). If the owner revokes the phone, its unused codes end and its used codes pause.

The QR code to pair a phone contains a code for one exchange, and not the token (`services/pairing.py`, `POST /api/pair`). The link `headwind://pair` opens in the app that the phone selects, and each app can ask for such links. Thus the code alone must not give access:

- The first phone that uses the code sends a secret of its own, the claim. From then on, the code works only with that claim.
- The server makes a random number for the phone. The app and the page show it. If a different app used the code first, the app of the owner has no number, and the owner does not allow the phone.
- The token is an HMAC of the code with the claim. A lost reply can come again, and the server keeps only hashes.
- All incorrect codes get the same answer. One address can try 60 times each minute, because a phone asks every 2 seconds while it waits.
- A token at once (`POST /phones/create`) stays for older apps, behind a button that tells the owner what it is.

The QR code for a friend contains the code only, and no `headwind://friend` link, for the same reason. The apps still open such a link from an older Headwind.

The owner can pair a phone with a different Headwind at any time, also during an upload. The id of an activity is a different activity there. Thus a request in the apps that sends something made for one server names that server: `session.call(server)` on Android, `session.call(on:)` on the iPhone. If the phone is not paired with it, nothing goes, and the file stays on the phone.

## Text that gets into a page

- Leaflet reads the names in its layers control as HTML. `HWMap.attach` escapes them.
- `static/js/actions.js` calls only functions that a script of Headwind made. It does not find an element by its id, and it goes from an element only to its form. `data-error` can only call a function by its name, because it starts without a click.
- Use the filter `handler_text` for a value between quotes in a handler.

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
