# Connecting your devices (Tailscale)

Tailscale gives every device a private address and a name, so a Windows PC, a
Mac and any other machine can reach each other without port forwarding or
shared subnets. This is also the simplest fix when two machines are cabled
together but sit on different address ranges.

## One-time setup

1. Install Tailscale on every device (tailscale.com/download) and sign in to
   the same account on each.
2. In the Tailscale admin console, turn on MagicDNS. Devices are then reachable
   by name, for example `ssh user@my-mac`.
3. Check the mesh from any device:

   ```
   python scripts/mesh_check.py
   python scripts/mesh_check.py --port 22 my-mac
   ```

## Mac: make it reachable

- Enable Remote Login: System Settings, General, Sharing, Remote Login. Then
  `ssh <user>@<mac-name>` works from any device on the tailnet.
- Optional file sharing: enable File Sharing in the same pane and open
  `smb://<mac-name>` from Windows.
- Keep the Mac awake while serving: `caffeinate -s` in a terminal, or disable
  sleep on power in Battery/Energy settings.
- Tailscale on an older Intel Mac needs a supported macOS release. If the app
  will not install, use the open-source `tailscaled` build instead.

## Cabled link between two machines (optional)

A USB Ethernet dongle on a Mac shows a `169.254.x.x` address when nothing
assigns one, and a PC with a static address on another range cannot talk to it.
Either let Tailscale handle it over any working network, or put both ends of
the cable on one range, for example the Mac on `192.168.50.1/24` and the PC on
`192.168.50.2/24` with no gateway on that cable.

## Using a remote model server

If one machine runs Ollama, bind it to the tailnet and point other tools at
`http://<machine-name>:11434`. Keep the address in your own user config or an
environment variable, never in tracked files. Only expose services to your own
tailnet, not to the public internet.
