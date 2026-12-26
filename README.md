# RADWIN 2000 Alpha (`RW-2050-6HC5`) — Mainline OpenWrt 25.12 Port

Mainline **OpenWrt 25.12 (`Linux 6.12`)** support, hardware reverse-engineering documentation, and dual-bank installation guide for the **RADWIN 2000 Alpha 5 GHz outdoor subscriber unit (`RW-2050-6HC5`, PCB `PC02681703 REV:0.00`, FCC ID `Q3K-5XSUALMOD`)**.

Designed to rescue discarded/surplus WISP radios and repurpose them as high-gain, weatherproof **OpenWrt + Reticulum (`rnsd`/`lxmd`/`rnsh`) + Stratum-1 GPS/1PPS (`gpsd`/`chrony`)** off-grid nodes — while leaving the factory RADWIN firmware **100% intact in Bank 1** for instant rollback.

![RADWIN RW-2050-6HC5 PCB mounted on 22 dBi aluminum flat-panel antenna backplate](docs/images/01-board-on-antenna-backplate.jpg)

---

## Verified Hardware Status (`OpenWrt 25.12-SNAPSHOT` / `Linux 6.12.122`)

Boots hands-free from **Bank 2** on power-cycle with **zero `kern.err` messages**:

| Subsystem | Hardware Silicon | Status in OpenWrt 25.12 |
| :--- | :--- | :--- |
| **SoC / RAM** | Qualcomm `IPQ4029` (4× Cortex-A7 @ 716 MHz), Samsung `K4B4G1646E-BMMA` (`512 MiB` DDR3L) | **Working** (`491 MiB` usable RAM) |
| **NAND Flash** | Winbond `W29N01GV/HV` (`128 MiB` SLC QPIC NAND, 10 partitions, `0:ART` read-only) | **Working** (Dual-bank UBI isolated) |
| **5 GHz Radio (`phy1`)** | Native IPQ4029 `wifi@a800000` + dual Qorvo `QPF4518` FEMs + integrated 22 dBi dual-pol panel | **Working** (2×2 MIMO `VHT-NSS 2`, factory `0:ART` `pre-cal-nvmem`, `bmi_id 0:21`, DTS `gpio-hog` RF switch/DCA, `ath10k` thermal & spectral scan) |
| **2.4 GHz Radio (`phy0`)** | Native IPQ4029 `wifi@a000000` + integrated PCB trace antenna | **Working** (1×1 AP/STA, factory `0:ART` `pre-cal-nvmem`, `bmi_id 0:20`, `ath10k` thermal) |
| **Ethernet & PoE** | Qualcomm `QCA8072` Gigabit PHY (`swport5` / `lan`) + `MNC G246204CE` + 24V–56V PoE (`TI LM5116`) | **Working** (DSA `lan@eth0`, factory `Eth_Mac` loaded from `0:ART`, `GPIO 18` Dying Gasp input exposed in DTS) |
| **GNSS & 1PPS** | Telit `SE868SY-D` (GPS/Galileo/BeiDou/QZSS) + `AMOTECH-RDW1` ceramic patch | **Working** (`GPIO 23` hog enables NMEA 4.10 on `/dev/ttyMSM1` @ 115200 8N1; `GPIO 10` → `/dev/pps0`) |
| **Watchdog & IRQs** | IPQ4029 Krait WDT0 (`0x0b017000`) + 4-core Cortex-A7 SMP | **Working** (`/dev/watchdog0` via `qcom-wdt`; `irqbalance` distributes Wi-Fi/EDMA/UART IRQs across all 4 cores) |
| **Bootloader** | Stock `ULCBoot` (`U-Boot 2012.07`, unsigned FIT, `CONFIG_SYS_BOOTM_LEN=8 MiB` bypassed via `FitzImage`) | **Working** (Hands-free Bank 2 boot; Bank 1 untouched) |

> **Hardware Variant Note:** `RW-2050-6HC5` (`HW_Rev=710H`, `FPGA_ID=0`) does **not** contain an Altera FPGA or AD9361 SDR (those are TVWS-only SKUs) and has no populated gyro (`U4`). Both 2.4 GHz and 5 GHz chains are driven directly by mainline `ath10k`. See [docs/HARDWARE.md](docs/HARDWARE.md) for full schematics-level notes, GPIO tables, and macro PCB photos.

---

## Flashing OpenWrt to Bank 2 (Safe Dual-Bank Install)

Your factory firmware lives in **Bank 1** (`kernel1`, `ubi_rootfs1`, `app1`, `rootfs_data` on `ubi0_7`). This procedure installs OpenWrt exclusively into **Bank 2** (`kernel2`, `ubi_rootfs2`, and `ubi0_8`), preserving Bank 1 untouched so you can revert anytime.

### Step 1: Connect 3.3V UART (Soldering Optional!)

Flip the PCB over to access the four clearly labeled gold test pads next to unpopulated `U29` / `J7`: **`GND`**, **`UART RX`**, **`UART TX`**, and **`DVDD33`** (do **not** connect `DVDD33` if powering the board via PoE). You can either lightly tack-solder 3 wires or hold pogo-pin test probes on the pads during the ~15-second bootloader step.

| Bare Back-Side UART Test Pads | Wired UART + Bench Power Reference |
| :---: | :---: |
| ![Back-side UART test pads](docs/images/06-pcb-back-uart-pads.jpg) | ![Wired UART and PoE bridge](docs/images/07-uart-wired-and-poe-bridge.jpg) |

Open a serial terminal at **`115200 8N1`, no flow control**:
```bash
picocom -b 115200 -f n /dev/ttyUSB0
```

### Step 2: Interrupt `ULCBoot` (Silent Stop Key: `dddas`)

> **Important:** RADWIN compiled `ULCBoot` with `CONFIG_AUTOBOOT_KEYED` (no countdown prompt is printed). Power on the unit via **24V passive PoE** (pins 4/5+, 7/8−) and immediately type **`dddas`** (lowercase) right after `eth0` initializes during the 2-second `bootdelay` to drop into the `(IPQ40xx) #` prompt.

### Step 3: Boot the RAM-Only `initramfs` Image

#### Option A — Fast TFTP over 24V Passive PoE (Recommended, ~10 seconds)
Set your host Ethernet interface to `192.168.1.10/24`, serve `openwrt-ipq40xx-generic-radwin_rw2050-6hc5-initramfs-zImage.itb` over TFTP, and paste at `(IPQ40xx) #`:
```text
setenv bootargs console=ttyMSM0,115200n8
setenv serverip 192.168.1.10
tftpboot 0x84000000 openwrt-ipq40xx-generic-radwin_rw2050-6hc5-initramfs-zImage.itb
bootm 0x84000000
```

#### Option B — No PoE Injector / Bench Power Only (UART Staging via `uart_send.py`, ~21 min)
If you don't have Ethernet hooked up yet:
1. Let stock Bank 1 boot and press **`f` + Enter** at `Press the [f] key and hit [enter] to enter failsafe mode` to enter the stock failsafe root shell.
2. Exit `picocom` (`Ctrl-A`, `Ctrl-X`) and stream the `initramfs` FIT image into RAM with per-chunk CRC32 + MD5 verification:
   ```bash
   python3 uart_send.py openwrt-ipq40xx-generic-radwin_rw2050-6hc5-initramfs-zImage.itb /tmp/openwrt-initramfs.itb
   ```
3. Reconnect `picocom`, stage it into unused `ubi0_4` (`ubi_rootfs2`), reboot, type **`dddas`**, and boot from `ubi_rootfs2`:
   ```sh
   ubiupdatevol /dev/ubi0_4 /tmp/openwrt-initramfs.itb && reboot
   ```
   At `(IPQ40xx) #`:
   ```text
   setenv bootargs console=ttyMSM0,115200n8 && setenv mtdids nand0=nand0 && setenv mtdparts mtdparts=nand0:0x7b00000@0x4c0000(fs) && ubi part fs && ubi read 0x84000000 ubi_rootfs2 && bootm 0x84000000
   ```

### Step 4: Flash Persistent OpenWrt into Bank 2

Once at the OpenWrt `initramfs` root shell (`root@OpenWrt:~#`), transfer the two Bank 2 release binaries (`kernel2` + `rootfs2`) over Ethernet (`192.168.1.1`) or Wi-Fi to `/tmp/`:
```bash
# Run on your host PC (replace 192.168.1.1 with the board's IP):
cat openwrt-25.12-ipq40xx-radwin_rw2050-6hc5-kernel2-zImage.itb  | ssh root@192.168.1.1 "cat > /tmp/kernel2.itb"
cat openwrt-25.12-ipq40xx-radwin_rw2050-6hc5-rootfs2.squashfs    | ssh root@192.168.1.1 "cat > /tmp/rootfs2.sqsh"
```

Then run this copy-paste block **on the RADWIN** (verifies volume names, flashes Bank 2 only, clears Bank 2's overlay, atomically preserves Bank 1's overlay as `rootfs1_data`, and sets `ULCBoot` to boot Bank 2 automatically):
```sh
set -e
ubiattach -m 9

# Safety check: verify volume layout before writing
test "$(ubinfo /dev/ubi0_3 | awk '/Name:/{print $2}')" = "kernel2"
test "$(ubinfo /dev/ubi0_4 | awk '/Name:/{print $2}')" = "ubi_rootfs2"
test "$(ubinfo /dev/ubi0_7 | awk '/Name:/{print $2}')" = "rootfs_data"
test "$(ubinfo /dev/ubi0_8 | awk '/Name:/{print $2}')" = "rootfs2_data"

# Flash Bank 2 kernel & SquashFS rootfs (Bank 1 untouched!)
ubiupdatevol /dev/ubi0_3 /tmp/kernel2.itb
ubiupdatevol /dev/ubi0_4 /tmp/rootfs2.sqsh

# Clear old Bank 2 UBIFS overlay (ubi0_8)
mkdir -p /tmp/mnt8 && mount -t ubifs /dev/ubi0_8 /tmp/mnt8
rm -rf /tmp/mnt8/* /tmp/mnt8/.[!.]* 2>/dev/null || true
umount /tmp/mnt8

# Atomically preserve Bank 1 overlay as rootfs1_data and activate Bank 2 as rootfs_data
ubirename /dev/ubi0 rootfs_data rootfs1_data rootfs2_data rootfs_data
sync && ubidetach -m 9

# Switch active boot bank to Bank 2 in 0:APPSBLENV
fw_setenv rdw_active_bank 2
fw_setenv rdw_current_bank 2
fw_setenv rdw_do_swu 0
fw_setenv rdw_boot_status 0
reboot
```

On reboot, `ULCBoot` automatically boots OpenWrt 25.12 from Bank 2 with `/dev/ubi0_8` mounted as your persistent `/overlay`.

### Reverting to Stock RADWIN Bank 1 (Anytime)
- **From OpenWrt:**
  ```sh
  ubirename /dev/ubi0 rootfs_data rootfs2_data rootfs1_data rootfs_data
  fw_setenv rdw_active_bank 1 && fw_setenv rdw_current_bank 1 && reboot
  ```
- **From `ULCBoot` (if needed, type `dddas` during boot):**
  ```text
  setenv rdw_active_bank 1 && setenv rdw_current_bank 1 && saveenv && reset
  ```

---

## Can This Be Flashed Over RJ45 PoE *Without* Opening the Enclosure (Zero-UART)?

Because the RJ45 PoE jack is the only external connector on the waterproof housing, we audited all three network-facing boot and upgrade paths in `0:APPSBL` (`ULCBoot`), stock `preinit`, and `oduCompIPQLinux`. Here is what a zero-UART installer would require if someone wanted to build one:

1. **Bootloader (`ULCBoot`) — No Ethernet Interruption:**
   - `ULCBoot` has `CONFIG_AUTOBOOT_KEYED` (`dddas`) bound strictly to the serial UART. It has **no** `netconsole`, **no** TFTP-auto-recovery trigger on power-up, and there is no physical reset button on the unit. You cannot interrupt `ULCBoot` from the RJ45 port.
2. **Stock OpenWrt `preinit` Failsafe — No External Trigger:**
   - Stock `/lib/preinit/30_failsafe_wait` broadcasts a standard OpenWrt preinit UDP packet, but only enters failsafe (`telnetd` / `dropbear` on Ethernet) when it receives `f` on serial or detects a physical button press (`/tmp/failsafe_button`). Because no button is populated on the sealed enclosure, failsafe cannot be triggered externally over PoE.
3. **Stock Web UI / RADWIN Manager Software Upgrade (SWU) — What Would Be Required:**
   - RADWIN's stock firmware exposes an authenticated Software Upgrade (SWU) pipeline over Ethernet/HTTPS handled by `oduCompIPQLinux` (`SWU::T1042::SWUInterface`), which writes `kernel2` + `ubi_rootfs2` into the inactive bank and sets `rdw_do_swu=1`.
   - To flash OpenWrt through this official RJ45-only SWU path without UART, an installer would need all **four** of the following:
     1. **Valid admin access** to the stock RADWIN Web UI / RADWIN Manager (not available on password-locked surplus units without a factory reset or UART).
     2. **A valid RADWIN SWU bundle container:** XML manifest + component payloads (`kernel2`, `ubi_rootfs2`) matching `CSwuValidationHelper` band/model checks.
     3. **SWU payload encryption:** `oduCompIPQLinux` (`CSwuUtils::DecryptBuf` / `EVP_aes_256_cbc`) decrypts incoming SWU bundles using RADWIN's proprietary encryption key before unpacking them to `/tmp/swu/img/`. *(This repository intentionally does **not** extract, store, or distribute proprietary vendor keys.)*
     4. **Handling `ULCBoot`'s SWU Rollback Counter (`rdw_do_swu=1`):** When stock SWU switches banks, it sets `rdw_do_swu=1` and `rdw_boot_attempts=2`. `ULCBoot` decrements `rdw_boot_attempts` on each boot and automatically rolls back to Bank 1 unless the newly booted OS clears `rdw_do_swu=0` and `rdw_boot_status=0` in `0:APPSBLENV` (`fw_setenv`) — which OpenWrt can easily do on first boot via `/etc/uci-defaults/` if flashed via SWU.

Because tapping the 3 back-side gold UART pads with pogo-pins takes ~15 seconds, requires zero proprietary vendor keys, and works even on password-locked surplus radios, **UART (`dddas`) + TFTP over RJ45 PoE** is our recommended, legally clean open-source install path.

---

## Building From Source (`openwrt-25.12`)

All board support files are exported cleanly under [`openwrt/`](openwrt/):
- [`openwrt/qcom-ipq4029-rw2050-6hc5.dts`](openwrt/qcom-ipq4029-rw2050-6hc5.dts) — Mainline Linux 6.12 DTS (`chosen { stdout-path }`, non-overlapping `reserved-memory`, 10 MTD partitions with `0:ART` read-only + `nvmem-layout`, `blsp1_uart2` GNSS + `GPIO 23` hog + `GPIO 10` `pps-gpio`, `GPIO 18` PoE Dying Gasp input hog, `GPIO 52/54/61/68` RF antenna switch & 0 dB DCA hogs set prior to `ath10k` probe, `QCA8072` DSA `lan`)
- [`openwrt/patches/0001-ipq40xx-add-radwin-rw2050-6hc5-support.patch`](openwrt/patches/0001-ipq40xx-add-radwin-rw2050-6hc5-support.patch) — Board profile (`Device/FitzImage` to bypass `ULCBoot`'s hardcoded `8 MiB` `gunzip` limit!), `02_network`, `05_set_iface_mac_ipq40xx.sh`, and `uboot-envtools` config
- [`openwrt/files/etc/rc.local`](openwrt/files/etc/rc.local) — Minimal local startup hook (RF & GPS GPIOs are handled directly in DTS)
- [`openwrt/radwin_rw2050-6hc5.defconfig`](openwrt/radwin_rw2050-6hc5.defconfig) — Minimal `diffconfig` including `ath10k` (non-CT) with `ATH10K_THERMAL` (`hwmon` °C sensors) + `ATH_SPECTRAL` (5 GHz hardware spectrum scan), `irqbalance`, `iw-full`, `gpsd`, `chrony`, `pps-tools`, `ubi-utils`, `uboot-envtools`, `gpiod-tools`, `ethtool`

```bash
# 1. Host prerequisites (Debian / Ubuntu)
sudo apt update && sudo apt install -y \
  build-essential libncurses-dev zlib1g-dev gawk git gettext \
  libssl-dev xsltproc rsync wget unzip python3 swig bison flex

# 2. Clone OpenWrt 25.12 and update feeds
git clone --depth=1 -b openwrt-25.12 https://git.openwrt.org/openwrt/openwrt.git radwin-openwrt
cd radwin-openwrt
./scripts/feeds update packages
./scripts/feeds install gpsd gpsd-clients chrony pps-tools libgpiod irqbalance

# 3. Apply RADWIN RW-2050-6HC5 board support from this repo
git apply /path/to/this-repo/openwrt/patches/0001-ipq40xx-add-radwin-rw2050-6hc5-support.patch
cp /path/to/this-repo/openwrt/qcom-ipq4029-rw2050-6hc5.dts \
   target/linux/ipq40xx/files-6.12/arch/arm/boot/dts/qcom/
mkdir -p files/etc
cp /path/to/this-repo/openwrt/files/etc/rc.local files/etc/rc.local
cp /path/to/this-repo/openwrt/radwin_rw2050-6hc5.defconfig .config

# 4. Build
make defconfig
make -j$(nproc) download
make -j$(nproc)
```

Outputs:
- RAM-only test image: `bin/targets/ipq40xx/generic/openwrt-ipq40xx-generic-radwin_rw2050-6hc5-initramfs-zImage.itb`
- Bank 2 standalone kernel (`kernel2`): `build_dir/target-arm_cortex-a7+neon-vfpv4_musl_eabi/linux-ipq40xx_generic/radwin_rw2050-6hc5-zImage.itb`
- Bank 2 SquashFS rootfs (`ubi_rootfs2`): `build_dir/target-arm_cortex-a7+neon-vfpv4_musl_eabi/linux-ipq40xx_generic/root.squashfs`

---

## Pre-Built Release Binaries (`v0.1.0-openwrt-25.12`)

Clean compiled binaries (zero `kern.err`, verified live on `RW-2050-6HC5` Bank 2) are attached to the GitHub Release:

| File | Size | SHA256 |
| :--- | :---: | :--- |
| `openwrt-ipq40xx-generic-radwin_rw2050-6hc5-initramfs-zImage.itb` | `10.2 MiB` | `9068322821aa0e92acc0f2b4b34d15ff79af638fa9f11363dca7a29f8a50dd70` |
| `openwrt-25.12-ipq40xx-radwin_rw2050-6hc5-kernel2-zImage.itb` | `3.5 MiB` | `82f47ffd7f3c73c5ba11328270f209f58ceabd4b8ffe39c603a55a22e2577dec` |
| `openwrt-25.12-ipq40xx-radwin_rw2050-6hc5-rootfs2.squashfs` | `5.3 MiB` | `9824a07737c10f8e58398c6ae1a32e6270a76bc290ae88d519f7dc297123b005` |
| `openwrt-ipq40xx-generic-radwin_rw2050-6hc5.manifest` | `4.0 KiB` | `a6d24bcbf20d85d61474b11026ea86b4cfc5fc5a19d7cf647d32afb22ea7aaf6` |

---

## Documentation & Utilities

- [`docs/HARDWARE.md`](docs/HARDWARE.md) — Complete silicon BOM, macro PCB photos, `HW_Cap` bitmask, `0:ART` layout, GPIO map, and NAND/UBI table
- [`docs/OPENWRT_PORTING.md`](docs/OPENWRT_PORTING.md) — Detailed `ULCBoot` internals (`CONFIG_SYS_BOOTM_LEN=8 MiB`, `dddas`, dual-bank `ubirename`) and bring-up verification notes
- [`uart_send.py`](uart_send.py) — Zero-dependency, CRC32-verified, echo-safe UART file transfer utility for stock failsafe (Python 2.7.3)

---

## Radio Compatibility, Narrowband (5 / 10 MHz) & Hardware Extras

### Can OpenWrt-Flashed Units Talk to Unmodified Stock RADWIN Radios?
- **No (different air interface):** Stock RADWIN firmware replaces 802.11 entirely with a proprietary TDMA/TDD air protocol (`app1/firmware/firmware.bin` + Xenomai `rt_ath10k.ko` + `oduCompIPQLinux`).
- **OpenWrt-to-OpenWrt & Standard Wi-Fi Compatibility:** Once flashed with OpenWrt, the 5 GHz 2×2 MIMO directional radio runs standard **IEEE 802.11a/n/ac** (`WDS` point-to-point bridges, **802.11s mesh** — `WMI_SERVICE_MESH_11S` enabled — `IBSS`, or AP/STA), so OpenWrt-flashed RADWIN units interoperate seamlessly with each other and with any standard 5 GHz OpenWrt, Ubiquiti, MikroTik, or Wi-Fi device.

### Narrowband Channel Widths (`5 / 7 / 10 / 14 MHz`) on IPQ4029 (`ath10k`)
- Stock RADWIN's proprietary firmware supports narrow `5 / 7 / 10 / 14 MHz` channels, which are **not** supported by Qualcomm's upstream 802.11ac `QCA4019` `ath10k` firmware (`firmware-5.bin`) or mainline Linux `ath10k` (hardware/firmware supports **`20 / 40 / 80 MHz`**).
- Even in amateur radio mesh ecosystems such as AREDN, `ipq40xx` (`QCA4019`) radios run standard `20 MHz` channels rather than `5/10 MHz` (which remain specific to legacy `ath9k` silicon).
- For maximum range and noise immunity on OpenWrt, configure `phy1` for **`20 MHz` (`HT20` / `VHT20`)** in FCC U-NII-3 (`5745–5825 MHz`) with the full calibrated TX power and integrated 22 dBi directional antenna.

### Hardware Extras Unlocked from Stock Firmware Analysis
- **Calibrated Radio Thermal Sensors (`CONFIG_ATH10K_THERMAL`):** `QCA4019` firmware advertises `WMI_SERVICE_THERM_THROT`; enabling `ATH10K_THERMAL` exposes live °C die temperatures for both 2.4 GHz and 5 GHz radios under `/sys/class/hwmon/` plus automatic thermal throttling inside the sealed radome.
- **Hardware 5 GHz Spectrum Analyzer (`CONFIG_PACKAGE_ATH_SPECTRAL`):** Exposes raw FFT spectral scan samples via `/sys/kernel/debug/ieee80211/phy1/ath10k/spectral_scan_ctl` so you can sweep 5 GHz interference using the 22 dBi directional panel.
- **Hardware PoE Dying Gasp (`GPIO 18`):** Exposed as named input `poe-dying-gasp` in the DTS (`~100 ms` capacitor holdup window when powered via standard **48–56V PoE**; stays LOW and inert on 24V passive PoE).
- **Hardware Watchdog (`/dev/watchdog0`):** IPQ4029 Krait WDT0 (`0x0b017000`) is enabled via `qcom-wdt` for automatic remote recovery.

---

## Regulatory Compliance (United States / FCC)

Encrypted links (such as **Reticulum**, which uses Curve25519 encryption by default) must operate exclusively in **FCC Part 15 unlicensed bands — specifically 5 GHz U-NII-3 (`5725–5850 MHz`, channels 149–165)** — obeying regional EIRP limits for point-to-point directional antennas. Do not transmit encrypted traffic on FCC Part 97 amateur-only allocations.

---

## Disclaimer

No proprietary RADWIN firmware, kernel modules, encryption keys, or unit-specific calibration/MAC/serial data are included in this repository. Never erase or overwrite `mtd8` (`0:ART`) or `mtd7` (`0:APPSBL`).
