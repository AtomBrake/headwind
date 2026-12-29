# Putting it on the internet safely

[← Headwind](../README.md)

Headwind has a login, a limit on sign-in tries, and protection against cross-site requests. But it is a **single admin account that protects years of health and location data**. If you connect it to the internet:

1. **Always use HTTPS.** We recommend a [Cloudflare Tunnel](#recommended-cloudflare-tunnel) (see below).
2. **Set `SESSION_COOKIE_SECURE=true`** when you use HTTPS.
3. **Use a strong password** of a minimum of 10 characters that you use for nothing else.
4. **Turn on the sign-in with a code** under **Settings → Address and login**. A person who finds your password then still cannot sign in.
5. **Do not forward a port on your router.** A tunnel does not need one.
6. Remember that the **phone app connects only to HTTPS** servers.

If you are the only person who connects, you can use a VPN (Tailscale or WireGuard). But the servers of your friends must be able to connect to your address, so the friend sync does not work through a VPN.

## Recommended: Cloudflare Tunnel

A [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) gives Headwind an HTTPS address, for example `https://headwind.example.com`. It does not open a port on your router. A small `cloudflared` container makes an outbound connection to Cloudflare, and Cloudflare sends your visitors through that connection.

Cloudflare manages the HTTPS certificates and does not publish your home IP address. The tunnel also works behind CGNAT. It is free. You need a domain with its DNS on Cloudflare, and a free Cloudflare account is sufficient.

**1. Create the tunnel.**

1. In the [Cloudflare dashboard](https://dash.cloudflare.com), open **Zero Trust → Networks → Tunnels**.
2. Select **Create a tunnel → Cloudflared**.
3. Give the tunnel a name, for example `headwind`.
4. On the install step, select **Docker**.
5. Copy the token from the end of the command: `--token eyJ…`. Do not run the command, because the compose file below runs `cloudflared` for you.

**2. Add a public hostname** for the tunnel. Some Cloudflare menus call it a *published application route*:

| Field | Value |
| --- | --- |
| Subdomain | `headwind` (or a different name) |
| Domain | your domain, e.g. `example.com` |
| Service type | `HTTP` |
| URL | `headwind:5001` |

`headwind:5001` is the name and port of the Headwind container on the Docker network that the two containers share. Cloudflare makes the DNS record for you.

**3. Put the token and address in `.env`**, adjacent to `docker-compose.yml`:

```bash
TUNNEL_TOKEN=eyJ...the token from step 1...
APP_URL=https://headwind.example.com
```

Any person who has the token can run your tunnel. Keep `.env` private, and do not commit it.

**4. Use a compose file that runs the two containers.** Replace the contents of `docker-compose.yml` with this:

```yaml
services:
  headwind:
    image: ghcr.io/atombrake/headwind:beta
    container_name: headwind
    # No "ports:" here. cloudflared reaches Headwind over the Docker network, so the tunnel is the only way in.
    volumes:
      - ./data:/data
      - ./garmin_tokens:/app/.garmin_tokens
    environment:
      - DATABASE_URL=/data/bike.db
      - SECRET_KEY=${SECRET_KEY:-}
      - APP_USERNAME=${APP_USERNAME:-admin}
      - APP_PASSWORD=${APP_PASSWORD:-}
      - APP_URL=${APP_URL}                # https://headwind.example.com, from .env
      - SESSION_COOKIE_SECURE=${SESSION_COOKIE_SECURE:-true}   # the login cookie only travels over HTTPS
      - TZ=${TZ:-}
      - LOG_LEVEL=${LOG_LEVEL:-}
    security_opt:
      - no-new-privileges:true
    restart: unless-stopped

  cloudflared:
    image: cloudflare/cloudflared:2026.12.2@sha256:1984c699f48667554b8249e4f4953bf3d217ec20a9f6974a3770fb79712087e4
    container_name: headwind-cloudflared
    command: tunnel --no-autoupdate run
    environment:
      - TUNNEL_TOKEN=${TUNNEL_TOKEN}      # from .env
    depends_on:
      - headwind
    restart: unless-stopped
```

**5. Start the containers:**

```bash
docker compose up -d
docker logs headwind-cloudflared    # look for "Registered tunnel connection"
```

Open `https://headwind.example.com` and sign in. The Cloudflare dashboard must now show the tunnel as **Healthy**.

Notes:

- **The limit on sign-in tries uses the address of each visitor.** `cloudflared` connects to Headwind from a private Docker address, which Headwind trusts by default. It sends the address of the visitor in `X-Forwarded-For`. Do not set `TRUSTED_PROXIES`.
- **Cloudflare limits uploads to 100 MB** on the free plan, and a Strava export zip is frequently larger. A video that you add to an activity on the web can also be larger. The iPhone and Android apps make a video smaller than this limit. To import a large zip, open the port on your home network for a short time:
  1. Add `ports: ["5001:5001"]` to the `headwind` service.
  2. Put `SESSION_COOKIE_SECURE=false` in `.env`. If you do not, the browser does not send the login cookie through plain HTTP.
  3. Run `docker compose up -d`.
  4. Import the zip at `http://<server-ip>:5001`.
  5. Undo the two changes, and run `docker compose up -d` again.
- **Cloudflare Access** (the sign-in page of Zero Trust) can add a second login in front of Headwind. But the phone app and the friend sync cannot go through it. If you turn it on, they stop working.
- **To pair the phone app**, set **Settings → Address and login** to the `https://` address, because the QR code contains it. If the address changes later, the iPhone and Android apps offer to move to the new address the next time that you open them.

## Other reverse proxies

You can use any HTTPS reverse proxy, for example [Caddy](https://caddyserver.com), nginx or Tailscale Serve. This is a minimum Caddyfile:

```caddy
headwind.example.com {
    reverse_proxy localhost:5001
}
```

Behind a proxy, Headwind trusts one `X-Forwarded-*` hop. It trusts the hop only from a loopback or private address, or from the addresses in `TRUSTED_PROXIES`. Thus a client that connects directly to port 5001 cannot use a false address to avoid the sign-in lock. Make sure that your proxy sets those headers. Also make sure that nobody can connect to port 5001 from outside.

**Direct clients with a private address.** In some configurations, a direct client can still arrive from a private address. Examples are Docker Desktop on Mac or Windows, the userland proxy of Docker, and a port that is published on your LAN. Such a client can give a new address at each try, and avoid the lock for one address (8 failures in 5 minutes).

A second limit prevents this. After 30 failures from all addresses together in 5 minutes, sign-in closes until the failures are older than 5 minutes. The headers have no effect on this limit. A browser that signed in before can still sign in, so a stranger cannot use this limit to keep you out. Browsers that are signed in and phones that are paired continue to work.

To remove the risk fully, set `TRUSTED_PROXIES`:

- If your proxy runs on the same machine as Headwind, use `TRUSTED_PROXIES=127.0.0.1,::1`.
- If your proxy runs in a different container, use its Docker network, for example `TRUSTED_PROXIES=172.18.0.0/16`. Get the value from `docker network inspect`.

If `TRUSTED_PROXIES` is not set, Headwind can accept forwarded headers from a private address that is not loopback. The log then shows this address one time.
