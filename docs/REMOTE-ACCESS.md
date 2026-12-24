# Putting it on the internet safely

[← Headwind](../README.md)

Headwind has a login, throttling and cross-site protections, but it is a **single shared admin account guarding years of health and location data**. If you expose it:

1. **Use HTTPS.** Always. The recommended way is a [Cloudflare Tunnel](#recommended-cloudflare-tunnel), below.
2. **Set `SESSION_COOKIE_SECURE=true`** once you're on HTTPS.
3. **Use a strong password** (the generated one is fine; your own must be at least 10 characters) — never `admin/admin`.
4. **Don't forward a port on your router.** A tunnel doesn't need one.
5. Remember that the **phone app only talks to HTTPS** servers.

If only you need to reach it, a VPN (Tailscale or WireGuard) is fine too. Friends' sync, though, needs an address their servers can reach, so it won't work over a VPN.

## Recommended: Cloudflare Tunnel

A [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) puts Headwind at an HTTPS address such as `https://headwind.example.com` without opening a port on your router. A small `cloudflared` container makes an outbound connection to Cloudflare, and Cloudflare sends your visitors down it. HTTPS certificates are handled for you, your home IP address isn't published, and it works behind CGNAT. It's free; you need a domain whose DNS is on Cloudflare (a free Cloudflare account is enough).

**1. Create the tunnel.** In the [Cloudflare dashboard](https://dash.cloudflare.com) open **Zero Trust → Networks → Tunnels** and choose **Create a tunnel → Cloudflared**. Give it a name (e.g. `headwind`). On the install step choose **Docker**. The command shown ends `--token eyJ…`: copy that token. You don't need to run the command, because the compose file below runs `cloudflared` for you.

**2. Add a public hostname** for the tunnel (Cloudflare's menus may call it a *published application route*):

| Field | Value |
| --- | --- |
| Subdomain | `headwind` (or any name you like) |
| Domain | your domain, e.g. `example.com` |
| Service type | `HTTP` |
| URL | `headwind:5001` |

`headwind:5001` is the Headwind container's name and port on the Docker network that both containers share. Cloudflare creates the DNS record for you.

**3. Put the token and address in `.env`** next to `docker-compose.yml`:

```bash
TUNNEL_TOKEN=eyJ...the token from step 1...
APP_URL=https://headwind.example.com
```

The token lets anyone run your tunnel, so keep `.env` private and don't commit it anywhere.

**4. Use a compose file that runs both containers.** Replace `docker-compose.yml` with this:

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

**5. Start it:**

```bash
docker compose up -d
docker logs headwind-cloudflared    # look for "Registered tunnel connection"
```

Open `https://headwind.example.com` and sign in. In the dashboard the tunnel should now show as **Healthy**.

Things to know:

- **Sign-in throttling still sees each visitor's own address.** `cloudflared` connects to Headwind from a private Docker address, which Headwind trusts by default, and passes the visitor's address in `X-Forwarded-For`. Leave `TRUSTED_PROXIES` unset.
- **Uploads through Cloudflare are limited to 100 MB** on the free plan, and a Strava export zip is often bigger. To import one, open the port on your home network for a while: add `ports: ["5001:5001"]` to the `headwind` service, put `SESSION_COOKIE_SECURE=false` in `.env` (or the login cookie won't be sent over plain HTTP), run `docker compose up -d`, and import at `http://<server-ip>:5001`. Then undo both changes and run `docker compose up -d` again.
- **Cloudflare Access** (Zero Trust's sign-in page) can add a second login in front of Headwind, but the phone app and friends' sync can't get past it. If you turn it on, those stop working.
- To pair the phone app, set **Settings → Address and login** to the `https://` address, because the pairing QR code is built from it. If the address changes later, the iPhone app offers to move to the new one the next time it opens.

## Other reverse proxies

Any HTTPS reverse proxy works: [Caddy](https://caddyserver.com), nginx, Tailscale Serve. A minimal Caddyfile:

```caddy
headwind.example.com {
    reverse_proxy localhost:5001
}
```

Behind a proxy Headwind trusts one `X-Forwarded-*` hop, but only from a loopback or private address (or the ones in `TRUSTED_PROXIES`), so a client reaching port 5001 directly can't fake its address to get round the sign-in lockout. Make sure your proxy sets those headers, and keep port 5001 unreachable from outside anyway.

Where a direct client can still arrive from a private address (Docker Desktop on Mac or Windows, Docker's userland proxy, a port published on your LAN), it can claim a new address on each attempt and dodge the per-address lockout (8 failures in 5 minutes). A second limit covers that: 30 failures from all addresses together in 5 minutes closes sign-in to everyone until they age out, whatever the headers say. Signed-in browsers and paired phones carry on as normal. If your proxy runs on the same machine as Headwind, `TRUSTED_PROXIES=127.0.0.1,::1` closes the gap completely; if it runs in another container, set its Docker network instead (e.g. `TRUSTED_PROXIES=172.18.0.0/16`, from `docker network inspect`). While `TRUSTED_PROXIES` is unset, the log says once when it believed forwarded headers from a private address that isn't loopback, naming the address.
