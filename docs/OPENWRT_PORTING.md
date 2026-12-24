# OpenWrt 25.12 Porting, Building & Testing Guide

## 1. Bootloader Requirements (`ULCBoot`)

`ULCBoot` (`U-Boot 2012.07-g7e1b46d`, `bootdelay=2`, `ipaddr=192.168.1.11`, `ethact=eth0`, `fdt_high=0x87000000`) boots standard **unsigned OpenWrt FIT images** directly:

- **Silent Autoboot Interrupt Key:** `ULCBoot` is compiled with `CONFIG_AUTOBOOT_KEYED` (no countdown prompt printed). To drop to the `(IPQ40xx) #` shell during the 2-second `bootdelay`, type **`dddas`** (lowercase) right after `eth0` initializes.
- **FIT Configuration Name:** `config@1`
- **Kernel Subimage (Important `ULCBoot` Limit):** Stock firmware uses `gzip`-compressed `Image`, **however disassembly of `0:APPSBL` (`ULCBoot`) reveals a hardcoded `CONFIG_SYS_BOOTM_LEN = 0x800000` (8 MiB) cap on `gunzip()`** (`GUNZIP: uncompress, out-of-mem or overwrite error`). Modern Linux 6.12 uncompressed `Image` exceeds 8 MiB (~12.6 MiB standalone, ~19.6 MiB with initramfs). Using OpenWrt's **`Device/FitzImage`** (`zImage` compressed with XZ + FIT `compression = "none"`, `Load Address = 0x80208000`, `Entry Point = 0x80208000`) routes through `ULCBoot`'s `memmove_wd()` path with **no 8 MiB ceiling**, while also shrinking the standalone kernel to ~3.5 MiB (fitting inside Bank 2's 4.6 MiB `kernel2` volume).
- **Integrity Verification:** `crc32` + `sha1` only (no RSA/secure boot signature)
- **RAM Load Address:** `0x84000000`
- **Bank Selection Env Vars (`mtd6` / `0:APPSBLENV`):**
  - `rdw_active_bank=1` (or `2`), `rdw_current_bank=1`, `rdw_kernel=kernel`, `rdw_rootfs=ubi_rootfs`, `rdw_boot_attempts=2`
  - `bootipq` loads `ubi0:<rdw_kernel><bank>` to `0x84000000` and passes `ubi.mtd=rootfs ubi.block=0,<rdw_rootfs><bank> root=/dev/ubiblock0_<id> rootfstype=squashfs`.

---

## 2. OpenWrt Target Files (`openwrt-25.12`)

Board profile **`radwin_rw2050-6hc5`** (`compatible = "radwin,rw2050-6hc5"`) adds/modifies:

1. `target/linux/ipq40xx/files-6.12/arch/arm/boot/dts/qcom/qcom-ipq4029-rw2050-6hc5.dts`
   - 512 MiB RAM + preserved `0x87000000–0x88000000` `reserved-memory`
   - Winbond QPIC NAND partitions (`0:SBL1`–`0:ART` read-only, `0:APPSBLENV` and `rootfs` writable) with `nvmem-layout` cells for `wifi0` (`0x1000`) and `wifi1` (`0x5000`)
   - `nand_pins` omits `gpio52`, `gpio54`, `gpio61`, `gpio68` so they remain usable as RF switch/DCA GPIOs
   - `blsp1_uart1` (console) + `blsp1_uart2` (GNSS `/dev/ttyMSM1`), `gpio-hog` on `GPIO 23` (GPS enable), `pps-gpio` on `GPIO 10`
   - `mdio` (`GPIO 6/7`, reset `GPIO 47`) + `gmac` + `switch` + `swport5` (`label = "lan"`)
2. `target/linux/ipq40xx/image/generic.mk` — `Device/radwin_rw2050-6hc5` (`Device/FitzImage`, `Device/UbiFit`, `SOC := qcom-ipq4029`, `BLOCKSIZE := 128k`, `PAGESIZE := 2048`, `DEVICE_PACKAGES := kmod-pps-gpio`)
3. `target/linux/ipq40xx/base-files/etc/board.d/02_network` — single-port `lan` + `Eth_Mac` from `0:ART`
4. `target/linux/ipq40xx/base-files/lib/preinit/05_set_iface_mac_ipq40xx.sh` — preinit MAC assignment from `0:ART`
5. `package/boot/uboot-tools/uboot-envtools/files/ipq40xx` — `/dev/mtd6 0x0 0x40000 0x20000 2`
6. `files/etc/rc.local` — initializes RF front-end GPIOs (`GPIO 52=0, 54=1` integrated antenna switch; `GPIO 61=0, 68=0` 0 dB DCA) while leaving them toggleable via `devmem`/`gpioset` during Phase 3 RF testing.

---

## 3. Building the Phase 3 RAM-Only `initramfs` Image

```bash
# Host build prerequisites (Debian/Ubuntu)
sudo apt update && sudo apt install -y \
  build-essential libncurses-dev zlib1g-dev gawk git gettext \
  libssl-dev xsltproc rsync wget unzip python3 swig bison flex

# Clone OpenWrt 25.12 and fetch packages feed
git clone --depth=1 -b openwrt-25.12 https://git.openwrt.org/openwrt/openwrt.git radwin-openwrt
cd radwin-openwrt
./scripts/feeds update packages
./scripts/feeds install gpsd gpsd-clients chrony pps-tools libgpiod

# Apply board DTS/patches, configure for radwin_rw2050-6hc5 + initramfs, and build
make defconfig
make -j$(nproc) download
make -j$(nproc)
```

Build artifact for Phase 3 boot:
```text
bin/targets/ipq40xx/generic/openwrt-ipq40xx-generic-radwin_rw2050-6hc5-initramfs-zImage.itb
```

---

## 4. Phase 3: Non-Destructive RAM-Only Boot

### Option A: TFTP over 24V Passive PoE (Fastest)

1. Power the board via a **24V passive PoE injector** (pins 4/5+, 7/8−) connected to your host Ethernet interface configured as `192.168.1.10/24` with a TFTP server serving the `initramfs-zImage.itb` file.
2. Open the serial console (`115200 8N1`) and interrupt `ULCBoot` during the 2-second `bootdelay`:
   ```text
   setenv serverip 192.168.1.10
   tftpboot 0x84000000 openwrt-ipq40xx-generic-radwin_rw2050-6hc5-initramfs-zImage.itb
   bootm 0x84000000
   ```
3. This boots completely in RAM without touching NAND. Power-cycling returns straight to stock Bank 1.

### Option B: UART Staging to Unused Bank 2 (`ubi_rootfs2`, No Ethernet Needed)

`ULCBoot` does not include `loady`/`loadb` UART transfer commands, so without Ethernet you can stage the `initramfs-zImage.itb` into unused Bank 2 (`ubi0_4` / `ubi_rootfs2`, 20.1 MiB) via the stock failsafe shell (which includes Python 2.7 and `ubiupdatevol`):

1. Boot into stock failsafe (`f` + Enter), transfer `initramfs-zImage.itb` to `/tmp/openwrt-initramfs.itb` (~21 min at 115200 baud using `uart_send.py`), and verify MD5.
2. Write to Bank 2 (`ubi0_4` only — Bank 1 and U-Boot env stay untouched):
   ```sh
   ubiupdatevol /dev/ubi0_4 /tmp/openwrt-initramfs.itb
   ```
3. Reboot, interrupt `ULCBoot`, and run a one-shot boot from `ubi_rootfs2`:
   ```text
   set mtdids nand0=nand0 && set mtdparts mtdparts=nand0:0x7b00000@0x4c0000(fs) && ubi part fs && ubi read 0x84000000 ubi_rootfs2 && bootm 0x84000000
   ```

### Phase 3 Hardware Verification Checklist (Verified on Live Hardware)

Verified inside live `OpenWrt 25.12-SNAPSHOT` (`Linux 6.12.122`, `radwin,rw2050-6hc5`):

- **CPU & RAM:** IPQ4029 quad-core Cortex-A7 (`716 MHz`), `491 MiB` usable RAM (`440 MiB` free in `initramfs`).
- **Ethernet & Factory MAC:** `ipqess-edma` + `qca8k-ipq4019` DSA (`lan@eth0` on `swport5`, QCA8075 PHY `90000.mdio-1:04`, PSGMII calibration clean); factory `Eth_Mac` loaded automatically from `0:ART` onto `eth0`, `lan`, and `br-lan`.
- **NAND, UBI & U-Boot Env:** `qcom-nandc` detects Winbond W29N01GV (`128 MiB`, 10 partitions, `0:ART` read-only); `ubiattach -m 9` attaches all 9 existing UBI volumes cleanly (`984 good PEBs, 0 bad, 0 corrupted`); `fw_printenv` reads `0:APPSBLENV` (`/dev/mtd6`) cleanly.
- **Dual-Band Wi-Fi (`ath10k`):** Both `phy0` (`a000000.wifi`, 2.4 GHz 1×1, `bmi_id 0:20`) and `phy1` (`a800000.wifi`, 5 GHz 2×2 MIMO, `bmi_id 0:21`) load factory `pre-cal-nvmem` from `0:ART` and passively scan live 2.4 GHz and 5 GHz (`5180 MHz` / `5805 MHz`) beacons cleanly.
- **GNSS & 1PPS:** `GPIO 23` DTS `gpio-hog` automatically enables the integrated Telit Altair GNSS module at boot; live NMEA 4.10 (`$GPGGA`/`$GNGLL`/`$GNGSA`/`$GBGSV`/`$GNRMC`/`$GNVTG`) streams immediately on `/dev/ttyMSM1` at `115200 8N1`, and `pps-gpio` registers `/dev/pps0` on `GPIO 10`.

---

## 5. Phase 4 (Verified): Persistent Dual-Bank Install in Bank 2

Stock RADWIN firmware remains 100% untouched in **Bank 1** (`kernel1`, `ubi_rootfs1`, `app1`, `rootfs1_data`), while mainline OpenWrt 25.12 boots automatically on power-cycle from **Bank 2** (`kernel2`, `ubi_rootfs2`, `rootfs_data` on `ubi0_8`):

1. **Ensure DTS Serial Console:** `ULCBoot`'s `bootipq` does not pass `console=ttyMSM0,115200n8`, so `qcom-ipq4029-rw2050-6hc5.dts` sets `chosen { stdout-path = "serial0:115200n8"; };`.
2. **Transfer Standalone Images:** Copy `radwin_rw2050-6hc5-zImage.itb` (`3.5 MiB`) and `root.squashfs` (`5.3 MiB`) over SSH/Wi-Fi to `/tmp/` while booted in Phase 3 `initramfs`.
3. **Write Bank 2 & Isolate Overlays (Bank 1 Untouched):**
   ```sh
   ubiattach -m 9
   ubiupdatevol /dev/ubi0_3 /tmp/kernel2.itb       # kernel2 (4.6 MiB)
   ubiupdatevol /dev/ubi0_4 /tmp/rootfs2.sqsh      # ubi_rootfs2 (20.1 MiB)

   # Clear old Bank 2 UBIFS overlay (ubi0_8)
   mkdir -p /tmp/mnt8 && mount -t ubifs /dev/ubi0_8 /tmp/mnt8
   rm -rf /tmp/mnt8/* /tmp/mnt8/.[!.]*
   umount /tmp/mnt8

   # Atomically preserve Bank 1 overlay as rootfs1_data and activate Bank 2 as rootfs_data
   ubirename /dev/ubi0 rootfs_data rootfs1_data rootfs2_data rootfs_data
   sync && ubidetach -m 9
   ```
4. **Switch Active Bank in `0:APPSBLENV`:**
   ```sh
   fw_setenv rdw_active_bank 2
   fw_setenv rdw_current_bank 2
   fw_setenv rdw_do_swu 0
   fw_setenv rdw_boot_status 0
   reboot
   ```
5. **Reverting to Stock Bank 1 (Anytime):**
   - From OpenWrt: `ubirename /dev/ubi0 rootfs_data rootfs2_data rootfs1_data rootfs_data && fw_setenv rdw_active_bank 1 && fw_setenv rdw_current_bank 1 && reboot`
   - Or from `ULCBoot` (type `dddas` during the 2-second bootdelay): `setenv rdw_active_bank 1 && setenv rdw_current_bank 1 && saveenv && reset`

---

## 6. Phase 5 (Next): Off-Grid Reticulum + Stratum-1 GPS/NTP Stack

- Configure `gpsd` (`/dev/ttyMSM1` + `/dev/pps0`) + `chrony` (Stratum-1 PPS refclock).
- Install **Reticulum** (`rnsd`, `lxmd`, `rnsh`) over FCC Part 15 **U-NII-3 (`5725–5850 MHz`)** links.
