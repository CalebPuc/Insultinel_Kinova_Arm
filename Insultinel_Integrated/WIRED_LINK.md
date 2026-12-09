# Optional Pi-to-lab Ethernet

Keep **Omen → Pi** over the existing Wi-Fi connection. Leave the **lab → Kinova** Ethernet connection alone. Use a spare Ethernet port or a USB-to-Ethernet adapter on the lab PC for the new cable to the Pi. If there is only one lab Ethernet port available, use the existing lab-to-Pi Wi-Fi route and run the default lab command. Do not plug the Pi into the arm's only working port.

Configure the new cable as a private two-device link. It does not need a default gateway, DNS, forwarding, or sharing. The example addresses must not already be in use on your local networks:

| Endpoint | Address on the new cable | Keep as it is |
|---|---|---|
| Pi | `192.168.77.1/30` | Wi-Fi used by the Omen |
| Lab PC | `192.168.77.2/30` | Arm's separate Ethernet link and Wi-Fi |

On both machines run `ip -br link` and `nmcli device status`, and identify the interface by checking which one appears or gains carrier when you plug in the **new cable**. If the physical arm still holds a head, do not unplug or modify its cable. On Pi 3 the wired interface is usually `eth0`; on the lab computer an adapter often appears as `enx...`.

**Pi** (assuming the new interface is `eth0`):

```bash
sudo nmcli connection add type ethernet ifname eth0 con-name insultinel-direct \
  ipv4.method manual ipv4.addresses 192.168.77.1/30 ipv4.never-default yes ipv6.method disabled
sudo nmcli connection up insultinel-direct
```

**Lab PC**, substituting its spare port name. Run from its desktop session if NetworkManager requires local authorization:

```bash
read -rp 'Spare lab Ethernet interface: ' iface
nmcli connection add type ethernet ifname "$iface" con-name insultinel-direct \
  ipv4.method manual ipv4.addresses 192.168.77.2/30 ipv4.never-default yes ipv6.method disabled
nmcli connection up insultinel-direct
ip route get 192.168.77.1
ip route get 192.168.1.10
```

The first route should use the spare port with source `192.168.77.2`; the second should still use the arm's existing port. If permission is denied, have the lab administrator configure the spare port once, or use the Wi-Fi path. Run the profile creation commands once per machine. For later runs `nmcli connection up insultinel-direct` reactivates it if needed.

On the **lab PC**:

```bash
ssh -i "$HOME/.ssh/insultinel_lab_pi" sentinel@192.168.77.1 hostname
```

On first use of the new IP, compare the host key with the one from `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` run on the Pi itself. When the hostname check works, use:
```bash
cd ~/Insultinel_Integrated
bash linux/start_lab.sh --wired
```

The Pi and Omen start commands stay the same. The same local status and watchdogs apply over either link.
