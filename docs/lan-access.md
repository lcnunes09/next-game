# Opening the app from another device on your home network

By default the app answers only on the PC that runs it. This guide turns on
access from a second device (a laptop, a phone) on the same home Wi-Fi, and
turns it off again. It is written for Windows with Docker running through WSL.

## What it opens, and what it does not

`next-game lan on` publishes **one** port: the web app on port 3000. The
database, Redis, Ollama and the backend API stay reachable from the PC itself
only. The app asks for a Steam sign-in on every page, and only the Steam account
named in `ALLOWED_STEAM_ID` can sign in, so another device on your network sees
the sign-in page and nothing else.

The connection is plain `http`, so anyone on the same network could watch the
traffic. Use it on a home network you trust, never on public Wi-Fi, and turn it
off when you do not need it.

## 1. Find the PC's address on your home network

On the Windows PC, open PowerShell and run:

```powershell
ipconfig
```

Find the adapter you are connected with (Wi-Fi or Ethernet) and note its
**IPv4 Address**, for example `192.168.1.50`. Do not use the address that WSL
or Docker show for themselves; other devices cannot reach those.

The address can change when the router hands out a new one. For a stable
address, give the PC a fixed ("reserved") address in the router's settings.

## 2. Turn LAN access on

In your WSL terminal, with the address from step 1:

```bash
next-game lan on 192.168.1.50
```

This saves the setting and recreates only the frontend container (no rebuild,
no data touched). `next-game lan status` and `next-game status` show whether it
is on.

## 3. Let the connection through Windows

Windows still has to accept the connection. Run these in PowerShell **as
administrator**.

### Firewall rule

```powershell
New-NetFirewallRule -DisplayName "NextGame LAN" -Direction Inbound `
  -Protocol TCP -LocalPort 3000 -Action Allow -Profile Private
```

`-Profile Private` limits the rule to networks Windows has marked Private. Your
home Wi-Fi should be one: Settings, Network & internet, Wi-Fi, your network,
Network profile type, Private. Do not use the Public profile.

### Reaching WSL from the network

How the connection reaches Docker depends on your setup. Try the app from the
second device (step 4) after the firewall rule; if it does not load, use the
option that matches you.

- **Docker Desktop (WSL 2 backend).** Usually nothing more is needed: Docker
  Desktop publishes the port on the Windows side itself.
- **WSL "mirrored" networking** (Windows 11 22H2 or newer). Add this to
  `.wslconfig` in your Windows user folder, then run `wsl --shutdown`:

  ```ini
  [wsl2]
  networkingMode=mirrored
  ```

  Mirrored mode has its own Hyper-V firewall, which blocks inbound connections
  by default. Allow port 3000 in it, in an administrator PowerShell:

  ```powershell
  New-NetFirewallHyperVRule -Name "NextGameLan" -DisplayName "NextGame LAN" `
    -Direction Inbound -VMCreatorId '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' `
    -Protocol TCP -LocalPorts 3000
  ```

- **Docker running inside WSL with the default (NAT) networking.** Forward the
  Windows port to WSL. Find WSL's address with `hostname -I` inside WSL, then in
  administrator PowerShell:

  ```powershell
  netsh interface portproxy add v4tov4 listenaddress=0.0.0.0 listenport=3000 `
    connectaddress=<address from hostname -I> connectport=3000
  ```

  WSL's address changes when WSL restarts, so repeat this after a restart (run
  `netsh interface portproxy delete v4tov4 listenaddress=0.0.0.0 listenport=3000`
  first).

## 4. Open it from the other device

On the second device, on the same Wi-Fi, open `http://192.168.1.50:3000`
(your address from step 1) and sign in with Steam.

`next-game lan on` restarts the frontend and the backend, and the backend takes
about 2 minutes to become healthy; wait for `next-game status` to say so before
linking Xbox. The Xbox sign-in sends you back to the address you opened the app
at, but only if the app knows it: the address you gave `lan on`, the origins in
`CORS_ALLOW_ORIGINS`, and `localhost`, `127.0.0.1` and `[::1]` on the same ports
(every port in that list). Any other address falls back to `localhost`, which
signs you out of that session; the backend log then says so.

Use exactly that address for sign-in. Steam sends you back to the address you
gave `next-game lan on`, so opening the app through `localhost` or a different
name on the second device will not complete the sign-in. While LAN access is on,
the app on the PC itself should also be opened at that address.

## 5. Turn it off

```bash
next-game lan off
```

This puts the app back on the PC only and restores the sign-in address from
`.env`. Remove the Windows pieces you added, in administrator PowerShell:

```powershell
Remove-NetFirewallRule -DisplayName "NextGame LAN"
# only if you added them:
netsh interface portproxy delete v4tov4 listenaddress=0.0.0.0 listenport=3000
Remove-NetFirewallHyperVRule -Name "NextGameLan"
```

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| The page does not load at all | The firewall rule is missing or the network profile is Public. Check step 3, and that both devices are on the same network (not a guest network). |
| Loads on the PC but not on the other device | The port is not forwarded to WSL (step 3, second part). |
| Sign-in returns to `localhost` or a different address | The address you opened is not the one you gave `next-game lan on`. Run `next-game lan on <address>` again with the right one. |
| Signed in, then sent back to the sign-in page | The session cookie was refused. Check that `NEXTAUTH_URL` in `.env` is `http://`, not `https://`, if you do not use HTTPS. |
| The address stopped working after a few days | The router gave the PC a new address. Reserve an address for it, then run `next-game lan on` with the new one. |
