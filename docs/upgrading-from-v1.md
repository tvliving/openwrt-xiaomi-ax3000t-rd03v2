# Upgrading from v1.x

Boot the release's RAM installer and run `sysupgrade` from there, keeping settings ([the RAM
installer without UART](no-uart-reflash.md)). v1.1 to v1.14 refuse an in-place sysupgrade (v1.0
does not); either way, an in-place update from v1.x has not been tested. That sysupgrade carries
v1.x files that do not fit kuncy7's NSS stack, which the release is built on. On the first boot,
`00-rd03v2-migrate-v1x` runs before every other first-boot script:

- It removes the `qca-nss-ecm` line from `/etc/uci-defaults/10_disable_services`, which
  `sysupgrade -b` writes into every config backup: one `/etc/init.d/<name> disable` line per
  service disabled at backup time. Every other line stays, so services you had disabled (a
  dumb AP's `dnsmasq`, `firewall` and `odhcpd`, for example) stay disabled. On v2 the
  `qca-nss-ecm` line does nothing (ECM is loaded by the NSS bring-up, not by that init
  script), and `qca-nss-drv disable` is what v2 does anyway (#51).
- It unsets `nss.general.topology`, so his `99-nss-topology` sets up the NSS plane as on a
  fresh install. The other `nss` options are the same on both.
- It removes `options ecm front_end_selection=0` from `/etc/modules.conf`.
- It removes the boot-flag and NSS-knob blocks from `/etc/rc.local` when they are unchanged.

It then sets `rd03v2.v2.migrated`, so later v2 upgrades skip it. What it did is in
`/etc/rd03v2-migrate.log` (from v2.1.1; the system log is not running yet when it runs). The radio paths
(`platform/soc@0/c000000.wifi`, `.../b00a040.wifi`) and port names are the same in both trees.

Signal readings drop by 31 dB on 2.4 GHz and 24 dB on 5 GHz against v1.x, for stations,
scan results and the probe signal alike: v1.x reads high (see [Not carried](what-this-port-adds.md#not-carried)).
Thresholds set against v1.x numbers (`rssi_reject_assoc_rssi`, `rssi_ignore_probe_request`,
usteer or DAWN settings, scripts) need the same amount taken off.

## Going back to an older release

**Check your flash chip first**, on the router over SSH:

```sh
cat /sys/class/mtd/mtd0/oobsize
```

- **128:** v2.1.4 is the oldest release that runs on your router, whichever way you flash it.
  v1.x and v2.0.0 to v2.1.3 force 4-bit error correction and cannot read this chip. Flashed from
  an installed v2, the bootloader should still start their kernel, which then waits forever for a
  flash it cannot read: LED off, no LAN, no Wi-Fi, no failsafe. Flashed from an old RAM installer,
  the kernel is written in a form the bootloader cannot read either.
- **64:** the releases since v1.7 can read your chip. v1.0 to v1.6 lack one that some units have,
  the Winbond W25N01KW, so don't go below v1.7.

**To another v2 release**, a plain `sysupgrade` does from v2.1.3 on; v2.0.0 to v2.1.2 need `-F`
once ([in-place updates](no-uart-reflash.md#in-place-updates)).

### Back to v1.x

The same route as the upgrade, in the other direction: boot a v1.x RAM installer and run
`sysupgrade` with a v1.x image from there ([the RAM installer without UART](no-uart-reflash.md)).
Restore a v1.x configuration backup, not one taken on v2. The v1.x `standard` image is the one
without NSS offload.

**Don't flash a v1.x image from the installed v2**, with `sysupgrade` or in LuCI. It has not been
tested, one user's router did not start after it (#66), and keeping settings, LuCI's default,
would carry a v2 configuration into v1.x. v2.1.3 and v2.1.4 accept such an image, because v1.x
has the same board name.

Releases after v2.1.4 refuse it, unless you insist with `sysupgrade -F` or LuCI's "Force
upgrade". On a 128-byte chip they refuse every image that forces 4-bit error correction, and
neither option overrides that. LuCI may still offer "Continue" after that refusal; nothing is
flashed then.

### If the router no longer starts

An upgrade does not touch the bootloader, which can restore Xiaomi's stock firmware over a cable,
without opening the router. You need stock 2.0.28 or later
([download and hash](https://github.com/ADCDS/xiaomi-openwrt-install/blob/main/docs/technical.md#getting-the-images)).

1. Connect a PC to a LAN port, and turn off its Wi-Fi and firewall.
   - **Windows:** use Xiaomi's MIWIFIRepairTool with that file.
   - **Linux:** rename the file to `recovery.bin`, put it in an empty folder, and run this with
     your network card instead of `eth0` and that folder instead of `/path/to/folder`:

     ```sh
     sudo ip addr add 192.168.31.100/24 dev eth0
     sudo dnsmasq --interface=eth0 --bind-dynamic --no-daemon --port=0 \
       --dhcp-range=192.168.31.20,192.168.31.200,5m \
       --dhcp-boot=recovery.bin,,192.168.31.100 --dhcp-option=66,192.168.31.100 \
       --enable-tftp --tftp-root=/path/to/folder --tftp-no-blocksize
     ```
2. Unplug the router, hold **reset**, plug it in, and keep holding until the LED blinks (8-10
   seconds). Then release.
3. Leave it alone for 15 minutes. Then, unless stock already answers at http://192.168.31.1,
   power-cycle it once.

Then [install again from stock](../README.md#installation). One user has gone from OpenWrt back to
stock with MIWIFIRepairTool; which flash chip that router had isn't known.

## Compared with v1.x

| | v1.x (branch `v1`) | v2 |
|---|---|---|
| Kernel | 6.12 | 6.18 (his release) |
| NSS | qosmio's stack, 12.5 firmware, maintained here | his stack on mainline stmmac, 12.5 firmware |
| Userspace packages | built here from a pinned OpenWrt snapshot; drifts from OpenWrt's feeds | OpenWrt's snapshot feeds, like his images |
| Kernel modules | release archive | our package repository for each release (`v2/<tag>/`) |
| Wi-Fi | NSS offload or host | NSS offload (default) or host; host mode is fixed here (965-967, tree patch 0005) |
