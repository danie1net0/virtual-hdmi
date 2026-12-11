#!/usr/bin/env bash
#
# install-edid.sh
# Installs a virtual monitor EDID on a video output, so the machine offers its modes with no
# monitor plugged in: the output looks connected to a monitor with these resolutions.
# Usually run by the app (virtual-monitor --install-edid, or the Install button), which generates
# the EDID and picks a free output.
#
# Puts the EDID in the boot image (initramfs-tools, dracut or mkinitcpio) and the kernel
# parameters drm.edid_firmware=OUTPUT:... and video=OUTPUT:e in the boot setup it finds. The boot
# image of the running kernel is built and checked before the boot setup changes; with
# initramfs-tools or dracut, then the initrd of every kernel of /usr/lib/modules newer than it (as
# sort -V orders them), which the boot loader starts first: one with no kernel image (vmlinuz, or
# Image, vmlinux, image or zImage, by architecture) is skipped with a note, and so is one whose
# build fails. Older kernels stay as they are; mkinitcpio -P builds every preset:
#   Armbian             /boot/armbianEnv.txt
#   Raspberry Pi        /boot/firmware/cmdline.txt (Raspberry Pi OS, Ubuntu), or /boot/cmdline.txt;
#                       on Debian's own images, whose raspi-firmware writes cmdline.txt again at
#                       every update-initramfs (its /etc/kernel/postinst.d/z50-raspi-firmware, which
#                       reads raspi-extra-cmdline; Raspberry Pi OS's hook of that name only copies
#                       the initrd), /etc/default/raspi-extra-cmdline, which it adds there
#                       whole: its first line ends the first line of cmdline.txt, the only one the
#                       firmware reads, so the parameters go there (on a new line before a comment
#                       there); then update-initramfs
#   kernelstub          Pop!_OS (systemd-boot)
#   systemd-boot        when it started the machine (its LoaderInfo EFI variable), the loader
#                       entries that start Linux (a linux line) in /boot, /efi or /boot/efi, and
#                       /etc/kernel/cmdline (written from the running command line when it has
#                       none and kernel-install, which writes the entries of new kernels from it, is
#                       there); also when those entries are the only boot setup found
#   GRUB                /etc/default/grub.d/99-virtual-monitor.cfg with update-grub (Debian, Ubuntu),
#                       else /etc/default/grub with grubby (Fedora), grub2-mkconfig (openSUSE) or
#                       grub-mkconfig (Arch); grubby drops every video= when it adds ours, so the
#                       video= of others (of the entries, GRUB_CMDLINE_LINUX and
#                       /etc/kernel/cmdline) go to it again. With none of those tools,
#                       /etc/default/grub (which stays after GRUB is removed) does not count: U-Boot
#                       and systemd-boot come next, and with neither the script stops with
#                       /etc/default/grub untouched
#   U-Boot              u-boot-menu: U_BOOT_PARAMETERS in /etc/default/u-boot, or /etc/kernel/cmdline
#                       when U_BOOT_PARAMETERS is empty there and in its conf.d fragments (where
#                       u-boot-update 4 takes them from then), with u-boot-update, which must put
#                       them in extlinux.conf; else /boot/extlinux/extlinux.conf itself
#   UKI                 /etc/kernel/cmdline (written from the running command line when it has
#                       none); when mkinitcpio builds the UKI and /etc/cmdline.d exists,
#                       /etc/cmdline.d/zz-virtual-monitor.conf, which mkinitcpio reads after
#                       /etc/kernel/cmdline and nearly every other file there and in its folders
#                       (one read after it that adds a drm.edid_firmware= or a video= of the output
#                       stops the script untouched): it holds the entries of others of them all,
#                       and our words and the drm.edid_firmware= of others leave /etc/kernel/cmdline
#                       (written from the running command line when it has none and there is no
#                       other file); then the UKI is built again with mkinitcpio -P, or with
#                       kernel-install add for the running kernel, then every other kernel of
#                       /usr/lib/modules (one with no kernel image is skipped with a note, and so is
#                       another one whose build fails), each after update-initramfs where
#                       initramfs-tools builds the initrd (Debian, Ubuntu), which then goes to
#                       kernel-install add as /boot/initrd.img-VERSION. A UKI the machine did not
#                       build (a distribution's ready kernel: no layout=uki in the install.conf and
#                       install.conf.d/*.conf files kernel-install reads, the last one counting)
#                       holds its own command line, and so does one of a mkinitcpio preset with
#                       --cmdline or --no-cmdline in its options: the
#                       script stops untouched, as it does when kernel-install has no image of the
#                       running kernel (/usr/lib/modules/VERSION/NAME or /boot/NAME-VERSION, NAME
#                       being vmlinuz, Image, vmlinux, image or zImage)
# A GRUB_CMDLINE_LINUX_DEFAULT or U_BOOT_PARAMETERS value in quotes, single quotes or none takes the
# parameters, also indented or after export; one it cannot read (over several lines, a backslash, a
# command in $(...) or backquotes, a ${...}, an unquoted value with quotes or other shell characters)
# stays as it is and stops the script with the parameters to add by hand. An empty U_BOOT_PARAMETERS
# (not one of blanks) starts from "ro quiet", which u-boot-update takes for it when its conf.d
# fragments, read after /etc/default/u-boot, leave the value empty too (none when one gives it a
# value). With no line that sets the value (none, or one that sets it only on a condition), a line
# at the end adds the parameters to what sh has for it: NAME="$NAME ...", after "ro quiet" for an
# empty U_BOOT_PARAMETERS, on that same condition. The entries of others in GRUB and
# U_BOOT_PARAMETERS values come from what sh reads in each file, also from a value the script cannot
# rewrite or a line that sets it on a condition, which keeps its drm.edid_firmware= before ours, and
# only from there: a line that a later one sets again gives none, since the kernel never gets it.
# Parameters of an earlier run go, on another output too. The kernel keeps only the last
# drm.edid_firmware=, so the entries of other outputs and EDIDs (a user's own) go into ours, after
# our entry: drm.edid_firmware=OUTPUT:edid/...,THEIRS. The kernel takes the first entry whose name
# starts the output's name, so DP-1:... before ours would also name DP-10; an entry of DP-10 comes
# before ours when ours is DP-1, which does not name DP-10 there. With GRUB, the entries of others
# in the drm.edid_firmware= of GRUB_CMDLINE_LINUX, which comes first on the kernel command line, go
# into ours too, and stay there as well for the recovery entries, which have only
# GRUB_CMDLINE_LINUX: only our entries leave it. Before the update-grub files are written, the
# script checks, on copies of /etc/default/grub and ours read with the other files of grub.d where
# they are (through their links too), that the GRUB_CMDLINE_LINUX_DEFAULT they would give holds the
# parameters, and stops with nothing written, naming the files of grub.d after ours that drop them
# (one that sets the value again, also on a condition, or adds a drm.edid_firmware= or a video= of
# the output after ours).
# /etc/default/grub is rewritten only when it loses a word.
# Every check wants ours as the last drm.edid_firmware= and the last video= of the output before a
# -- word, the ones the kernel keeps (a video= of the output before ours does no harm), and the
# parameters that a stop gives to add by hand hold the entries of others, as the script would write
# them (from the running command line where it writes none).
# Comment lines (# ...) of the command line files stay as they are; a file with only comments
# gets the parameters on a new line (an /etc/kernel/cmdline that a UKI is built from, the running
# command line with them). raspi-firmware copies raspi-extra-cmdline whole, so a comment on its
# first line would be read: the parameters go on a new line before it, and its other lines stay.
# The parameters go before a -- word, after which the kernel hands the words to init; in a file of
# lines that make one command line (/etc/kernel/cmdline, the options lines of a systemd-boot entry),
# on the first line, before a -- of the lines after it. Where they must come after the words of
# others (a value that adds to an earlier one, /etc/cmdline.d, the boot entries of grubby and the
# kernel options of kernelstub, which add them at the end), a -- before them stops the script with
# the parameters to add by hand.
# The EDID goes to /lib/firmware, where the kernel looks for it; with no boot image tool, the
# kernel reads it from there.
# On NVIDIA it needs the open kernel modules (the only ones for RTX 50) with nvidia-drm.modeset=1.
# NixOS (/etc/NIXOS) writes its boot entries from its configuration, and an ostree system
# (/run/ostree-booted: Fedora Silverblue, Kinoite) has /usr read-only: the script stops untouched
# there, with the lines to add by hand.
#
# Usage (from the project folder):
#   sudo bash scripts/install-edid.sh [EDID] [OUTPUT] [MODE]
#     EDID defaults to edid/virtual-monitor.bin (3440x1440, 2560x1080, 3008x1260 and 2360x1640, on
#     clocks every GPU generates); OUTPUT defaults to $CONNECTOR, then HDMI-A-1. The outputs are
#     the names after "cardN-" in /sys/class/drm. MODE (WIDTHxHEIGHT@RATE, whole numbers) makes the
#     video= word video=OUTPUT:MODEe, so the output lists that size even when its driver reads no
#     EDID, as a virtual machine's when the hypervisor passes none (the app gives one for a Virtual
#     output).
#
# ROOT=/folder writes the files under /folder instead of / (used by the tests).
#
# To undo, take the parameters out again, or copy back the *.before-edid file it kept, then apply it
# and reboot. The parameters are drm.edid_firmware=... and video=OUTPUT:e (video=OUTPUT:MODEe with a
# MODE, which takes the place of video=OUTPUT:e below); a drm.edid_firmware= that
# also lists other entries keeps them (drm.edid_firmware=OUTPUT:edid/...,DP-2:edid/a.bin becomes
# drm.edid_firmware=DP-2:edid/a.bin):
#   GRUB:       Debian, Ubuntu: sudo rm /etc/default/grub.d/99-virtual-monitor.cfg && sudo update-grub
#               (a drm.edid_firmware= of your own that was in GRUB_CMDLINE_LINUX_DEFAULT of
#               /etc/default/grub moved into that file: put it back there, or copy back
#               /etc/default/grub.before-edid)
#               Fedora: sudo cp /etc/default/grub.before-edid /etc/default/grub (else
#               grub2-mkconfig --update-bls-cmdline brings them back), then
#               sudo grubby --update-kernel=ALL --remove-args="drm.edid_firmware video=OUTPUT:e", which
#               also drops the entries of your own: add back your drm.edid_firmware= (the one in
#               /etc/default/grub) with sudo grubby --update-kernel=ALL --args="drm.edid_firmware=..."
#               openSUSE, Arch: sudo cp /etc/default/grub.before-edid /etc/default/grub, then
#               grub2-mkconfig -o /boot/grub2/grub.cfg or grub-mkconfig -o /boot/grub/grub.cfg
#   U-Boot:     take them out of U_BOOT_PARAMETERS in /etc/default/u-boot (or copy back
#               u-boot.before-edid), or out of /etc/kernel/cmdline when it was used, then
#               sudo u-boot-update
#   kernelstub: sudo kernelstub -d "drm.edid_firmware=OUTPUT:edid/virtual-monitor.bin video=OUTPUT:e"
#   systemd-boot: take them out of /etc/kernel/cmdline and of the options line of each entry in
#               /boot/loader/entries, /efi/loader/entries or /boot/efi/loader/entries. After a kernel
#               update, the entries come from /etc/kernel/cmdline and the *.before-edid copies are of
#               entries that are gone, so do not copy those back. An /etc/kernel/cmdline the script
#               wrote (see the UKI below) stays, without them.
#   UKI:        with /etc/cmdline.d/zz-virtual-monitor.conf (mkinitcpio), delete that file: our words
#               are there alone, and a drm.edid_firmware= of your own that moved into it from
#               /etc/kernel/cmdline goes back there (or copy back /etc/kernel/cmdline.before-edid).
#               Else take them out of /etc/kernel/cmdline, or copy back its .before-edid. When
#               /etc/kernel/cmdline.absent-before-edid exists, the script wrote /etc/kernel/cmdline from
#               the running command line: delete only that mark and keep the file, since without it
#               mkinitcpio and kernel-install take the running command line, which holds the parameters
#               until the next boot. Then sudo mkinitcpio -P, or, for the running kernel (uname -r)
#               and each kernel VERSION in /usr/lib/modules, sudo kernel-install add VERSION KERNEL
#               INITRD, KERNEL being /usr/lib/modules/VERSION/vmlinuz, or /boot/vmlinuz-VERSION where
#               that one is missing (Debian, Ubuntu), or the same with Image, vmlinux, image or zImage
#               (arm64, ppc64le, s390x, 32-bit ARM); skip a folder with none, and INITRD
#               /boot/initrd.img-VERSION with initramfs-tools (Debian, Ubuntu), nothing otherwise
#   Debian's raspi-firmware: sudo cp /etc/default/raspi-extra-cmdline.before-edid
#               /etc/default/raspi-extra-cmdline (empty when the script made the file), then
#               sudo update-initramfs -u
#   the others: sudo cp FILE.before-edid FILE (armbianEnv.txt, cmdline.txt, extlinux.conf)
# Then, to remove the EDID itself, delete /lib/firmware/edid/virtual-monitor.bin and the boot image
# hook (/etc/initramfs-tools/hooks/edid-virtual-monitor, /etc/dracut.conf.d/90-edid-virtual-monitor.conf
# or /etc/mkinitcpio.conf.d/virtual-monitor.conf) and build the boot image again, for the running
# kernel (uname -r) and each newer VERSION in /usr/lib/modules:
#   sudo update-initramfs -u -k VERSION, sudo dracut -f --kver VERSION or sudo mkinitcpio -P

set -euo pipefail

# Globs, [[ < ]] and sort go in byte order, the order in which the sh of update-grub and
# u-boot-update (dash) reads the files of grub.d and conf.d whatever the locale: LC_COLLATE=C, also
# for the tools. An LC_ALL would hide it, so its value goes to the other categories instead: the
# tools keep the user's language (the GRUB menu that update-grub writes) and characters
use_byte_order() {
    export LC_COLLATE=C
    [[ -n "${LC_ALL:-}" ]] || return 0
    export LC_CTYPE="$LC_ALL" LC_NUMERIC="$LC_ALL" LC_TIME="$LC_ALL" LC_MONETARY="$LC_ALL" LC_MESSAGES="$LC_ALL" \
        LC_PAPER="$LC_ALL" LC_NAME="$LC_ALL" LC_ADDRESS="$LC_ALL" LC_TELEPHONE="$LC_ALL" LC_MEASUREMENT="$LC_ALL" \
        LC_IDENTIFICATION="$LC_ALL"
    unset LC_ALL
}

use_byte_order

[[ "$(id -u)" -eq 0 ]] || { echo "Run with sudo." >&2; exit 1; }

# CDPATH= keeps cd quiet: with an exported CDPATH it prints the folder, which pwd prints again
SCRIPT_FOLDER="$(CDPATH= cd -- "$(dirname "$0")" && pwd)"
ROOT="${ROOT:-}"
EDID_SOURCE="${1:-$SCRIPT_FOLDER/../edid/virtual-monitor.bin}"
EDID_RELATIVE="edid/virtual-monitor.bin"
EDID_TARGET="$ROOT/lib/firmware/$EDID_RELATIVE"
# Where versions up to 0.7.0 put it: the kernel reads it there only where /lib links to /usr/lib
OLD_EDID="$ROOT/usr/lib/firmware/$EDID_RELATIVE"
CONNECTOR="${2:-${CONNECTOR:-HDMI-A-1}}"
[[ "$CONNECTOR" =~ ^[A-Za-z]+(-[A-Za-z]+)?-[0-9]+$ ]] || { echo "Invalid CONNECTOR: $CONNECTOR (like HDMI-A-1 or DP-1)" >&2; exit 1; }
# A size the output also gets with no EDID: a virtual machine's video (virtio-gpu, QXL, Bochs) reads
# no EDID when the hypervisor passes it none, and the kernel adds the mode of video=OUTPUT:MODE
MODE="${3:-}"
[[ -z "$MODE" || "$MODE" =~ ^[0-9]+x[0-9]+@[0-9]+$ ]] || { echo "Invalid MODE: $MODE (like 2560x1440@60)" >&2; exit 1; }
FIRMWARE_PARAMETER="drm.edid_firmware=${CONNECTOR}:${EDID_RELATIVE}"
VIDEO_PARAMETER="video=${CONNECTOR}:${MODE}e"
PARAMETERS="$FIRMWARE_PARAMETER $VIDEO_PARAMETER"
# A drm.edid_firmware= word whose entries start with ours, or with entries of a longer name of
# this output before ours (see firmware_value), between blanks or line breaks (an extended regular
# expression)
FIRMWARE_PATTERN="[[:space:]]drm.edid_firmware=(${CONNECTOR}[^,:[:space:]]+:[^,[:space:]]*,)*${CONNECTOR}:${EDID_RELATIVE}[,[:space:]]"
# Our video= word between blanks or line breaks
VIDEO_PATTERN="[[:space:]]${VIDEO_PARAMETER}[[:space:]]"
# A -- word between blanks or line breaks: the kernel hands the words after it to init
INIT_WORD_PATTERN="[[:space:]]--[[:space:]]"
ARMBIAN_ENVIRONMENT="$ROOT/boot/armbianEnv.txt"
GRUB="$ROOT/etc/default/grub"
GRUB_DROP_IN_FOLDER="$ROOT/etc/default/grub.d"
GRUB_DROP_IN="$GRUB_DROP_IN_FOLDER/99-virtual-monitor.cfg"
KERNELSTUB_CONFIGURATION="$ROOT/etc/kernelstub/configuration"
UBOOT_DEFAULTS="$ROOT/etc/default/u-boot"
EXTLINUX="$ROOT/boot/extlinux/extlinux.conf"
KERNEL_COMMAND_LINE="$ROOT/etc/kernel/cmdline"
COMMAND_LINE_FOLDER="$ROOT/etc/cmdline.d"
# mkinitcpio reads the files of /etc/cmdline.d in sort -V order, where names with digits first
# (99-...) come before the ones with letters (root.conf): ours comes after nearly every name
COMMAND_LINE_DROP_IN="$COMMAND_LINE_FOLDER/zz-virtual-monitor.conf"
# The name an earlier run gave it
OLD_COMMAND_LINE_DROP_IN="$COMMAND_LINE_FOLDER/99-virtual-monitor.conf"
RASPI_FIRMWARE_HOOK="$ROOT/etc/initramfs/post-update.d/z50-raspi-firmware"
# Debian's raspi-firmware hook above runs this one, which writes cmdline.txt
RASPI_FIRMWARE_KERNEL_HOOK="$ROOT/etc/kernel/postinst.d/z50-raspi-firmware"
RASPI_EXTRA_COMMAND_LINE="$ROOT/etc/default/raspi-extra-cmdline"
LOADER_FOLDERS=("$ROOT/boot/loader/entries" "$ROOT/efi/loader/entries" "$ROOT/boot/efi/loader/entries")
# systemd-stub, the start of every UKI, leaves this EFI variable at boot
STUB_INFORMATION="$ROOT/sys/firmware/efi/efivars/StubInfo-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f"
# The boot loader that started the machine names itself here: systemd-boot, and GRUB from 2.12
LOADER_INFORMATION="$ROOT/sys/firmware/efi/efivars/LoaderInfo-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f"

# A file the script wrote itself (see write_running_command_line) has an absent-before-edid mark
# instead, which holds what the script wrote there last (see replace_file)
keep_original() {
    forget_stale_mark "$1"
    [[ -e "$1.before-edid" || -e "$1.absent-before-edid" ]] || cp "$1" "$1.before-edid"
}

# A mark that holds something else than the file is stale when the file lacks the parameters: the
# file was deleted and written again since, by hand, and the mark goes, so that the file is kept. A
# file that holds them is still the one the script wrote, edited by hand since: a copy of it would
# bring them back on an undo
forget_stale_mark() {
    [[ -e "$1.absent-before-edid" ]] || return 0
    [[ "$(cat "$1")" != "$(cat "$1.absent-before-edid")" ]] || return 0
    holds_parameters "$(cat "$1")" || rm -f "$1.absent-before-edid"
}

# What may come before NAME= in a shell assignment (an extended regular expression)
ASSIGNMENT_PREFIX='^[[:space:]]*(export[[:space:]]+)?'

# Replaces FILE with CONTENT (or writes it, when there is none) through a copy in the same folder, so
# that a power cut or a full disk leaves the old file or the new one, never half of one; the copy
# keeps the owner and permissions. The mark of a file the script wrote itself gets CONTENT too (see
# keep_original)
replace_file() (
    file="$1"
    new="$file.virtual-monitor-new"
    [[ ! -e "$file" ]] || cp -p "$file" "$new"
    printf '%s\n' "$2" > "$new"
    mv -f "$new" "$file"
    [[ ! -e "$file.absent-before-edid" ]] || printf '%s\n' "$2" > "$file.absent-before-edid"
)

# awk functions for kernel arguments (output is this output, edid our EDID, video "video=OUTPUT:",
# mode the MODE).
# An entry ([OUTPUT:]FILE) of drm.edid_firmware= is ours when its file is our EDID (or the
# edid/ultrawide.bin of the first versions) or its output is this one; the others are a user's own.
ARGUMENT_FUNCTIONS='
    function is_firmware(word) { return word ~ /^drm\.edid_firmware=/ }

    function is_our_entry(entry,    file) {
        file = substr(entry, index(entry, ":") + 1)
        return file == edid || file == "edid/ultrawide.bin" || index(entry, output ":") == 1
    }

    # LIST, a comma list, with ENTRY at the end (an empty ENTRY adds nothing)
    function join(list, entry) {
        if (list != "" && entry != "") { list = list "," }
        return list entry
    }

    # OTHERS with the entries of the drm.edid_firmware= word that are not ours (after its 18
    # characters), each once; named gets video=OUTPUT:e for each OUTPUT our entries name: what a run
    # added there
    function add_entries(word, named, others,    count, entries, position, entry) {
        if (!is_firmware(word)) { return others }
        count = split(substr(word, 19), entries, ",")
        for (position = 1; position <= count; position++) {
            entry = entries[position]
            if (is_our_entry(entry)) { named["video=" substr(entry, 1, index(entry, ":") - 1) ":e"] = "named"; continue }
            if (index("," others ",", "," entry ",")) { continue }
            others = join(others, entry)
        }

        return others
    }

    # Every drm.edid_firmware= goes, since the kernel keeps only the last one (the entries of the
    # others come back in ours), and so do video= of this output and the video=OUTPUT:e of named
    function is_ours(word, named) { return is_firmware(word) || index(word, video) == 1 || (word in named) }

    # The drm.edid_firmware= word with only the entries of others, or nothing when it has none
    function firmware_of_others(word,    scratch, entries) {
        split("", scratch)
        entries = add_entries(word, scratch, "")
        if (entries == "") { return "" }
        return "drm.edid_firmware=" entries
    }

    # What stays of the word: nothing when it is ours; with keep, a drm.edid_firmware= keeps the
    # entries of others (GRUB_CMDLINE_LINUX, which the recovery entries of GRUB have alone)
    function kept_word(word, named) {
        if (keep && is_firmware(word)) { return firmware_of_others(word) }
        if (is_ours(word, named)) { return "" }
        return word
    }

    # OTHERS with the entries of others in the drm.edid_firmware= words of ARGUMENTS (see add_entries)
    function collect(arguments, named, others,    count, words, position) {
        count = split(arguments, words, /[[:space:]]+/)
        for (position = 1; position <= count; position++) { others = add_entries(words[position], named, others) }
        return others
    }

    # Whether the entry of others names an output whose name starts with ours (DP-10 when ours is
    # DP-1): the kernel takes the first entry whose name starts the name of the output, so ours,
    # before it, would name that output too
    function is_longer_name(entry) { return index(entry, output) == 1 && index(entry, ":") }

    # The value of drm.edid_firmware=: our entry first, so that no entry of others (OTHERS, a comma
    # list) names our output before it, and those of a longer name of ours before it
    function firmware_value(others,    count, entries, position, before, after) {
        count = split(others, entries, ",")
        for (position = 1; position <= count; position++) {
            if (is_longer_name(entries[position])) { before = join(before, entries[position]); continue }
            after = join(after, entries[position])
        }

        return join(join(before, output ":" edid), after)
    }

    # The parameters, with the entries OTHERS in our drm.edid_firmware=
    function parameters(others) { return "drm.edid_firmware=" firmware_value(others) " " video mode "e" }

    # TEXT, a line of words, with WORD at the end (an empty WORD adds nothing)
    function spaced(text, word) {
        if (text != "" && word != "") { text = text " " }
        return text word
    }

    # ARGUMENTS without ours, then, with ADD, the parameters with the entries OTHERS. They go before
    # the first -- word: the kernel hands the words after it to init, and they stay after ours
    function rewritten(arguments, named, others, add,    count, words, position, word, kept, init) {
        count = split(arguments, words, /[[:space:]]+/)
        for (position = 1; position <= count; position++) {
            word = kept_word(words[position], named)
            if (word == "--" || init != "") { init = spaced(init, word); continue }
            kept = spaced(kept, word)
        }

        if (add) { kept = spaced(kept, parameters(others)) }
        return spaced(kept, init)
    }

    # Whether the line of arguments rewritten now gets the parameters: the first one (the lines of a
    # command line, where no -- of a later line comes before it), or the last (shell assignments,
    # where the last one counts)
    function is_chosen() {
        if (scope == "first") { return line == 1 }
        return scope == "last" && line == lines
    }

    # The file is read twice. The first reading (collecting) gathers the entries of others and the
    # outputs named in every line of arguments, and counts the lines; the second rewrites them. With
    # scope all, each line from what it holds, since each one is used alone (the labels of
    # extlinux.conf); with first or last, the lines add up, so the parameters, with the entries of
    # all of them, go only on the first line or on the last
    function rewrite(arguments,    line_named) {
        if (collecting) { others = collect(arguments, named, others); lines++; return arguments }
        line++
        if (scope != "all") { return rewritten(arguments, named, others, added != "" && is_chosen()) }
        split("", line_named)
        return rewritten(arguments, line_named, collect(arguments, line_named, ""), added != "")
    }

    BEGIN { split("", named) }
'

# The awk variables of ARGUMENT_FUNCTIONS
ARGUMENT_VARIABLES=(-v "output=$CONNECTOR" -v "edid=$EDID_RELATIVE" -v "video=video=${CONNECTOR}:" -v "mode=$MODE")

# Rewrites the kernel arguments after PREFIX, an awk regular expression, on the lines of FILE that
# match it (FILE PREFIX MISSING [all|first [ADDED]]): drops the parameters of an earlier run and
# adds ADDED ($PARAMETERS by default; empty adds nothing), on every such line (all, the default: each
# line is used alone) or, when the lines are joined into one command line, on the first one (first),
# before every -- of the lines, with the entries of others of every line. A comment line stays as it
# is (mkinitcpio and kernel-install skip them in /etc/kernel/cmdline). With no such line, the
# parameters go on a new line that starts with MISSING.
set_arguments() (
    content="$(arguments_content "$@")"
    replace_file "$1" "$content"
)

# What set_arguments writes in FILE (same arguments)
arguments_content() (
    program='
        FNR == 1 { collecting = (NR == 1) }
        !/^[[:space:]]*#/ && match($0, prefix) { $0 = substr($0, 1, RLENGTH) rewrite(substr($0, RLENGTH + 1)); matched++ }
        !collecting { print }
        END { if (!matched && added != "") { print missing rewritten("", named, others, added) } }
    '

    awk -v prefix="$2" -v missing="$3" -v scope="${4:-all}" -v added="${5-$PARAMETERS}" "${ARGUMENT_VARIABLES[@]}" \
        "$ARGUMENT_FUNCTIONS$program" "$1" "$1"
)

# FILE with the kernel arguments of the shell variable NAME rewritten (FILE NAME DEFAULT ADDED
# [OTHERS [KEEP [parameters]]]): the parameters of an earlier run dropped from every NAME= line and
# ADDED added to the last one, with the entries OTHERS alone: the entries of others in what sh gives
# NAME, which holds those of a line the last one adds to (NAME="$NAME splash"), and not those of a
# line that a later one sets again, which the kernel never gets; with KEEP, a drm.edid_firmware=
# keeps the entries of others instead (see kept_word); with parameters, only the parameters it adds,
# with those entries, instead of FILE. The assignment may be indented or follow export; the value
# may be in double or single quotes, or in none (it gets double quotes), and
# blanks or a comment may follow it. With no NAME= line, NAME="$NAME ADDED" comes at the end, after
# a line that sets NAME to DEFAULT when it is empty (nothing, with ADDED empty), so that what sh had
# for NAME stays; the line that gets ADDED starts from DEFAULT too when its value is empty.
# The file is run with sh afterwards, so a value whose rewrite could run a command stays as it is:
# with no closing quote, a backslash, $(, ${ or a backquote between double quotes, or an unquoted
# word beyond plain kernel argument characters.
variable_content() (
    program='
        # The value rewritten; an empty one that gets the parameters starts from DEFAULT, as a
        # missing line does: the tool takes DEFAULT for an empty value (u-boot-update:
        # ${U_BOOT_PARAMETERS:-ro quiet}, where blanks are not empty), and the parameters make it
        # not empty
        function started(value,    arguments) {
            arguments = rewrite(value)
            if (value != "" || arguments != parameters(others)) { return arguments }
            return rewritten(missing, named, others, added)
        }

        # Between double quotes, only a backslash, a command or a ${...} can hold a quote that does
        # not close the value, and words of theirs must not move: such values stay as they are
        function quoted(value, quote,    body, closing, inside) {
            body = substr(value, 2)
            closing = index(body, quote)
            if (!closing) { return value }
            inside = substr(body, 1, closing - 1)
            if (quote == "\"" && inside ~ /[\\`]|\$[({]/) { return value }
            return quote started(inside) quote substr(body, closing + 1)
        }

        # The value ends at the first blank, or at the end of the line
        function bare(value,    word) {
            match(value, /[[:space:]]|$/)
            word = substr(value, 1, RSTART - 1)
            # A string, not /.../: there, busybox awk reads \/ in brackets as a backslash too
            if (word !~ "^[A-Za-z0-9_.,:=/+@%-]*$") { return value }
            return "\"" started(word) "\"" substr(value, RSTART)
        }

        function assigned(value,    quote) {
            quote = substr(value, 1, 1)
            if (quote == "\"" || quote == apostrophe) { return quoted(value, quote) }
            return bare(value)
        }

        # With no NAME= line, NAME may still get a value from sh (a line that sets it on a condition,
        # [ -e FILE ] || NAME="..."): the line at the end adds ADDED to it, after DEFAULT when it is
        # empty. A test, not ${NAME:-DEFAULT}, so that a new run can rewrite the line
        function appended() {
            if (missing != "") { print "[ -n \"$" name "\" ] || " name "=\"" missing "\"" }
            print name "=\"$" name " " rewritten("", named, others, added) "\""
        }

        # The collecting reading gathers the outputs our entries name in every NAME= line, and also
        # the entries of others there: those go, and the rewrite has OTHERS alone
        BEGIN { given = others }
        FNR == 1 { collecting = (NR == 1); others = given }
        match($0, assignment name "=") { $0 = substr($0, 1, RLENGTH) assigned(substr($0, RLENGTH + 1)); matched++ }
        !collecting && wanted == "content" { print }
        END { if (wanted == "parameters") { print parameters(others); exit } }
        END { if (!matched && added != "") { appended() } }
    '

    awk -v name="$2" -v missing="$3" -v added="$4" -v others="${5:-}" -v keep="${6:-}" -v wanted="${7:-content}" -v scope=last \
        -v apostrophe="'" -v assignment="$ASSIGNMENT_PREFIX" "${ARGUMENT_VARIABLES[@]}" "$ARGUMENT_FUNCTIONS$program" "$1" "$1"
)

# The value that the shell assignments in CONTENT give the variable NAME, as the tool that reads
# the file (grub-mkconfig, u-boot-update) sees it
assigned_value() (
    sh -c "$1"$'\n'"printf '%s' \"\$$2\" >&3" 3>&1 >/dev/null
)

# Whether the kernel arguments TEXT hold the parameters, in the order of firmware_value, before the
# first -- word (the kernel hands the words after it to init), ours as the last drm.edid_firmware=
# there, the only one the kernel keeps
holds_parameters() {
    has_last_parameters "$(kernel_part "$1")"
}

# Whether the kernel arguments TEXT hold the parameters before the first -- word, maybe with a
# drm.edid_firmware= after ours
has_parameters_before_init() {
    has_parameters "$(kernel_part "$1")"
}

# The kernel arguments TEXT up to the first -- word, with a blank at each end (TEXT gets one at each
# end first, so that a -- at either end is a word)
kernel_part() (
    text=" $1 "
    printf '%s' "${text%%[[:space:]]--[[:space:]]*} "
)

# Whether TEXT, which starts and ends with a blank, holds the parameters anywhere
has_parameters() {
    [[ "$1" =~ $FIRMWARE_PATTERN && "$1" =~ $VIDEO_PATTERN ]]
}

# Whether TEXT, which starts and ends with a blank, holds ours as its last drm.edid_firmware= word
# and as its last video= word of this output, the ones the kernel keeps (what follows the last one
# of each is matched alone): a video= of this output before ours does no harm
has_last_parameters() {
    [[ " drm.edid_firmware=${1##*[[:space:]]drm.edid_firmware=}" =~ $FIRMWARE_PATTERN && " video=${CONNECTOR}:${1##*[[:space:]]video=${CONNECTOR}:}" =~ $VIDEO_PATTERN ]]
}

# Whether the kernel arguments TEXT, which lack the parameters before their first -- word (see
# has_parameters_before_init), hold them after it, where the kernel hands them to init
passes_parameters_to_init() {
    has_parameters " $1 "
}

# Whether the kernel arguments TEXT hold a -- word anywhere
has_init_words() {
    [[ " $1 " =~ $INIT_WORD_PATTERN ]]
}

# Stops on the parameters that come after a -- word in WHERE (WHERE PARAMETERS [COMMAND]: PARAMETERS
# the ones to add by hand, COMMAND the one that applies them after the change)
stop_on_init_words() {
    echo "The kernel parameters would come after a -- word in $1: the kernel hands the words after it to init." >&2
    echo "Add them by hand before the --${3:+, then run $3}: $2" >&2
    exit 1
}

# Sets the parameters in the shell variable NAME of FILE (FILE NAME DEFAULT [OTHERS], see
# variable_content); stops with FILE untouched when the result does not hold them, giving the
# parameters that variable_content adds, with the entries of others
set_variable_arguments() (
    content="$(variable_content "$1" "$2" "$3" "$PARAMETERS" "${4:-}")"
    value="$(assigned_value "$content" "$2")"
    parameters="$(variable_content "$1" "$2" "$3" "$PARAMETERS" "${4:-}" "" parameters)"
    holds_parameters "$value" || stop_on_variable_value "$1" "$2" "$value" "$parameters"
    replace_file "$1" "$content"
)

# Stops on VALUE, what sh gives the variable NAME of FILE (FILE NAME VALUE PARAMETERS), which lacks
# the parameters as the kernel reads them: a line after ours adds a drm.edid_firmware= or a video=
# of the output (one that sets the value on a condition), they come after a -- word of an earlier
# line (NAME="$NAME ..."), or the value could not be rewritten (see variable_content)
stop_on_variable_value() {
    has_parameters_before_init "$3" && stop_on_later_parameters "$2 in $1" "$4"
    passes_parameters_to_init "$3" && stop_on_init_words "the value of $2 in $1" "$4"
    echo "Could not add the kernel parameters to $2 in $1: its value spans lines, or has a backslash, a command or quotes inside." >&2
    echo "Add them by hand: $4" >&2
    exit 1
}

# Stops on a drm.edid_firmware= or a video= of the output that comes after ours in WHERE (WHERE
# PARAMETERS), which the kernel would keep in place of ours
stop_on_later_parameters() {
    echo "A drm.edid_firmware= or a video=$CONNECTOR: would come after ours in $1: the kernel keeps only the last one of each." >&2
    echo "Put them by hand in place of that one (they hold the entries of a drm.edid_firmware=): $2" >&2
    exit 1
}

# Among the words read, one per line: the ones to remove, one per line (old), or the entries
# of the drm.edid_firmware= of others, as a comma list (others)
old_parameters() (
    program='
        !seen[$0]++ { others = add_entries($0, named, others) }
        END {
            if (wanted == "others") { print others; exit }
            for (word in seen) { if (is_ours(word, named)) { print word } }
        }
    '

    awk -v wanted="$1" "${ARGUMENT_VARIABLES[@]}" "$ARGUMENT_FUNCTIONS$program"
)

# The parameters with the drm.edid_firmware= entries OTHERS (a comma list, maybe empty), in the
# order of firmware_value
merged_parameters() (
    awk -v others="$1" "${ARGUMENT_VARIABLES[@]}" "$ARGUMENT_FUNCTIONS"'BEGIN { print parameters(others) }'
)

# update-initramfs and dracut build the boot image of one kernel, mkinitcpio those of its presets
builds_kernel_initrds() {
    command -v update-initramfs >/dev/null || command -v dracut >/dev/null
}

# The initrd of the kernel VERSION, with update-initramfs or else dracut
build_kernel_initrd() {
    if command -v update-initramfs >/dev/null; then
        update-initramfs -u -k "$1"
        return
    fi

    dracut -f --kver "$1"
}

# The boot image of the running kernel. Newer kernels get theirs after the check
# (build_newer_kernel_initrds), and older ones none: an old kernel whose modules were removed breaks
# the generation
build_boot_image() {
    if builds_kernel_initrds; then
        build_kernel_initrd "$KERNEL_VERSION"
        return
    fi

    # Arch names its images after the preset, not the kernel version: build them all
    mkinitcpio -P
}

# The kernels of /usr/lib/modules newer than the running one, oldest first, in the order of sort -V
# (see version_order), in which grub-mkconfig puts the newest kernel first
newer_kernel_versions() (
    place=older
    {
        echo "$KERNEL_VERSION"
        other_kernel_versions
    } | version_order | while IFS= read -r version; do
        [[ "$version" != "$KERNEL_VERSION" ]] || { place=newer; continue; }
        [[ "$place" == older ]] || echo "$version"
    done
)

# The boot loader starts the newest kernel, which may be an update that waits for the reboot, and
# Debian's raspi-firmware copies the newest initrd to /boot/firmware: each kernel newer than the
# running one gets the EDID in its initrd too. A folder of /usr/lib/modules with no kernel image (see
# kernel_image) is what a removed kernel left: files that are not its image can stay there
# (depmod's modules.dep until Debian's purge, the modules.builtin of the linux-base package that
# Debian's headers keep, modules that DKMS built). Its initrd would start no kernel, and Debian's
# raspi-firmware would copy it to /boot/firmware as the newest, next to an older kernel. Each such
# folder, and a kernel whose build fails, gets a note, and the others still get theirs. mkinitcpio
# -P built every preset already
build_newer_kernel_initrds() (
    builds_kernel_initrds || return 0
    for version in $(newer_kernel_versions); do
        echo "==> Adding the EDID to the boot image of kernel $version, newer than the running one"
        image="$(kernel_image "$version")"
        [[ -n "$image" ]] || { echo "    No kernel image for $version, neither $ROOT/usr/lib/modules/$version/NAME nor $ROOT/boot/NAME-$version, NAME being vmlinuz, Image, vmlinux, image or zImage (a removed kernel left its modules): no boot image to build."; continue; }
        build_kernel_initrd "$version" || echo "    The boot image of $version could not be built: that kernel may start without the virtual monitor."
    done
)

boot_image_tool_present() {
    command -v update-initramfs >/dev/null || command -v dracut >/dev/null || command -v mkinitcpio >/dev/null
}

# The running kernel's image is built and checked first: a failure there stops the script before
# the boot setup changes
update_boot_image() {
    if ! boot_image_tool_present; then
        echo "    No update-initramfs, dracut or mkinitcpio: no boot image to build; the kernel reads the EDID from /lib/firmware."
        return
    fi

    build_boot_image
    check_boot_image
    build_newer_kernel_initrds
}

# What the lister (COMMAND ARGUMENTS...) prints, nothing when it is not installed; one that fails
# after printing the EDID still counts
image_listing() {
    command -v "$1" >/dev/null && "$@" 2>/dev/null
}

# The listings of the mkinitcpio images, the fallback ones aside
initcpio_listings() (
    for image in "$ROOT"/boot/initramfs-*.img; do
        [[ "$image" != *-fallback.img ]] || continue
        image_listing lsinitcpio "$image"
    done
)

# The tool whose listing of the boot image names the EDID, or nothing. A listing is read whole: with
# pipefail, "lister | grep -q" fails when grep stops early and the lister dies of SIGPIPE.
edid_lister() (
    listing="$(image_listing lsinitrd --kver "$KERNEL_VERSION")"
    [[ "$listing" != *"$EDID_RELATIVE"* ]] || { echo lsinitrd; return; }
    listing="$(image_listing lsinitramfs "$ROOT/boot/initrd.img-$KERNEL_VERSION")"
    [[ "$listing" != *"$EDID_RELATIVE"* ]] || { echo lsinitramfs; return; }
    listing="$(initcpio_listings)"
    [[ "$listing" != *"$EDID_RELATIVE"* ]] || echo lsinitcpio
)

check_boot_image() (
    echo "==> Checking that the EDID is in the image"
    lister="$(edid_lister)"
    [[ -n "$lister" ]] || { echo "    The EDID was not found in the boot image; stopping before touching the boot setup." >&2; exit 1; }
    echo "    ok ($lister)"
)

set_armbian_parameters() {
    echo "==> Adjusting the kernel parameters in $ARMBIAN_ENVIRONMENT"
    keep_original "$ARMBIAN_ENVIRONMENT"
    set_arguments "$ARMBIAN_ENVIRONMENT" '^extraargs=' 'extraargs='
    grep '^extraargs=' "$ARMBIAN_ENVIRONMENT"
}

# Debian and Ubuntu read /etc/default/grub.d/*.cfg after /etc/default/grub, and a file there
# (the cloud images' 50-cloudimg-settings.cfg) can set GRUB_CMDLINE_LINUX_DEFAULT again
uses_grub_drop_in() {
    [[ -d "$GRUB_DROP_IN_FOLDER" ]] && command -v update-grub >/dev/null
}

# What each of the FILES, read alone by sh as update-grub and grub-mkconfig read them, gives
# GRUB_CMDLINE_LINUX and GRUB_CMDLINE_LINUX_DEFAULT: also a value that variable_content leaves as it
# is (over several lines, with a backslash...), which keeps its drm.edid_firmware= and comes before
# ours on the kernel command line
grub_values() (
    script='for file in "$@"; do
    (GRUB_CMDLINE_LINUX=""; GRUB_CMDLINE_LINUX_DEFAULT=""; . "$file"; printf "%s\n%s\n" "$GRUB_CMDLINE_LINUX" "$GRUB_CMDLINE_LINUX_DEFAULT" >&3)
done'
    sh -c "$script" sh "$@" 3>&1 >/dev/null
)

# The entries of others in the drm.edid_firmware= words of the lines of kernel arguments read, each
# once, as a comma list
other_entries() {
    awk "${ARGUMENT_VARIABLES[@]}" "$ARGUMENT_FUNCTIONS"'{ others = collect($0, named, others) } END { print others }'
}

# The entries of others in the drm.edid_firmware= of the GRUB_CMDLINE_LINUX and
# GRUB_CMDLINE_LINUX_DEFAULT values of the FILES (see other_entries)
grub_other_entries() {
    grub_values "$@" | other_entries
}

# The parameters go in a file of their own that runs last and adds to what the others set. A
# drm.edid_firmware= of the user's in the files update-grub reads (/etc/default/grub, then the
# *.cfg files of grub.d) moves into ours, which comes last and alone counts; the one of
# GRUB_CMDLINE_LINUX stays there too. Ours of an earlier run is read first, so that the entries it
# holds keep their order. /etc/default/grub and ours change first in copies, in a folder of their
# own, which the check reads in place of them, next to the other files of grub.d where they are:
# when it stops, nothing was written. Ours is written whole first, so that a failed write loses none
# of the entries of others that the old one and /etc/default/grub hold
set_grub_drop_in_parameters() (
    for file in "$GRUB_DROP_IN" "$GRUB" "$GRUB_DROP_IN_FOLDER"/*.cfg; do
        [[ ! -e "$file" ]] || files+=("$file")
    done

    parameters="$(merged_parameters "$(grub_other_entries "${files[@]}")")"
    comment="# Virtual monitor EDID, written by install-edid.sh. To undo: delete this file and run update-grub (a drm.edid_firmware= of your own in GRUB_CMDLINE_LINUX_DEFAULT of /etc/default/grub moved here: put it back there)."
    drop_in="$comment"$'\n'"GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $parameters\""
    copy="$(mktemp -d "${TMPDIR:-/tmp}/install-edid.XXXXXX")"
    trap 'rm -rf "$copy"' EXIT
    cp "$GRUB" "$copy/grub"
    printf '%s\n' "$drop_in" > "$copy/drop-in"
    remove_grub_parameters "$copy/grub" GRUB_CMDLINE_LINUX_DEFAULT
    remove_grub_parameters "$copy/grub" GRUB_CMDLINE_LINUX keep
    check_grub_drop_in "$copy" "$parameters"

    echo "==> Adjusting the kernel parameters in $GRUB_DROP_IN"
    replace_file "$GRUB_DROP_IN" "$drop_in"
    cat "$GRUB_DROP_IN"
    copy_back_grub "$copy/grub"
    update-grub
)

# The files update-grub reads, one per line, in its order, for the copy FOLDER (see
# set_grub_drop_in_parameters): /etc/default/grub, then the *.cfg files of grub.d, ours where its
# name puts it; FOLDER/grub and FOLDER/drop-in stand for /etc/default/grub and ours, and the others
# are read where they are, through their links, as update-grub reads them
grub_files_in_order() (
    echo "$1/grub"
    placed=""
    for file in "$GRUB_DROP_IN_FOLDER"/*.cfg; do
        [[ "$file" != "$GRUB_DROP_IN" ]] || continue
        [[ -n "$placed" || "$file" < "$GRUB_DROP_IN" ]] || { echo "$1/drop-in"; placed=yes; }
        echo "$file"
    done

    [[ -n "$placed" ]] || echo "$1/drop-in"
)

# What sh gives GRUB_CMDLINE_LINUX_DEFAULT, update-grub reading each file that exists in turn, for
# the copy FOLDER: the files in FOLDER/files (see grub_files_in_order), the value after the file of
# line N in FOLDER/value-N (the empty one before them in FOLDER/value-0), the last one in
# FOLDER/value. The names of sh have a prefix that no file it reads would use
read_grub_values() (
    grub_files_in_order "$1" > "$1/files"
    while IFS= read -r file; do
        read_files+=("$file")
    done < "$1/files"

    script='virtual_monitor_folder="$1"
shift
virtual_monitor_count=0
GRUB_CMDLINE_LINUX_DEFAULT=""
printf "%s" "$GRUB_CMDLINE_LINUX_DEFAULT" > "$virtual_monitor_folder/value-0"
for virtual_monitor_file in "$@"; do
    [ -e "$virtual_monitor_file" ] && . "$virtual_monitor_file"
    virtual_monitor_count=$((virtual_monitor_count + 1))
    printf "%s" "$GRUB_CMDLINE_LINUX_DEFAULT" > "$virtual_monitor_folder/value-$virtual_monitor_count"
done
printf "%s" "$GRUB_CMDLINE_LINUX_DEFAULT" > "$virtual_monitor_folder/value"'
    sh -c "$script" sh "$1" "${read_files[@]}" >/dev/null
)

# The files of grub.d that update-grub reads after ours, as read_grub_values left them in the copy
# FOLDER, that change GRUB_CMDLINE_LINUX_DEFAULT and leave it without the parameters: they set it
# again, also on a condition, or add a drm.edid_firmware= or a video= of the output after ours
grub_files_after_drop_in() (
    count=0
    later=""
    while IFS= read -r file; do
        count=$((count + 1))
        previous="$(cat "$1/value-$((count - 1))")"
        value="$(cat "$1/value-$count")"
        [[ -z "$later" || "$value" == "$previous" ]] || holds_parameters "$value" || echo "    $file"
        [[ "$file" != "$1/drop-in" ]] || later=yes
    done < "$1/files"
)

# A file of grub.d read after ours can set GRUB_CMDLINE_LINUX_DEFAULT again or add a
# drm.edid_firmware= or a video= of the output after ours, and ours adds to a value that may hold a
# --: what update-grub would read with the copy FOLDER (FOLDER PARAMETERS) must hold the parameters
# before it, ours as the last drm.edid_firmware= and video= of the output; else the script stops with
# PARAMETERS, the ones of our file, to add by hand
check_grub_drop_in() (
    read_grub_values "$1"
    value="$(cat "$1/value")"
    holds_parameters "$value" && return
    stop_on_grub_init_words "$value" "$2"
    stop_on_later_grub_files "$1" "$2"
)

# Stops on the parameters that VALUE, what update-grub would read (VALUE PARAMETERS, see
# check_grub_drop_in), holds only after a -- word; with them before it, a later file drops them
stop_on_grub_init_words() {
    has_parameters_before_init "$1" && return
    passes_parameters_to_init "$1" || return 0
    stop_on_init_words "GRUB_CMDLINE_LINUX_DEFAULT, as update-grub reads it from $GRUB and the files of $GRUB_DROP_IN_FOLDER" "$2" update-grub
}

# Stops on the files of grub.d after ours that drop the parameters (FOLDER PARAMETERS, see
# grub_files_after_drop_in)
stop_on_later_grub_files() {
    echo "update-grub would not pass the kernel parameters: a file of $GRUB_DROP_IN_FOLDER read after $GRUB_DROP_IN sets GRUB_CMDLINE_LINUX_DEFAULT again, or adds a drm.edid_firmware= or a video=$CONNECTOR: after ours:" >&2
    grub_files_after_drop_in "$1" >&2
    echo "Add them by hand there, then run update-grub: $2" >&2
    exit 1
}

# The shell variable NAME of FILE (/etc/default/grub or its copy) loses the parameters of an earlier
# run (an earlier version wrote them there) and the drm.edid_firmware= of others, now in ours (FILE
# NAME [keep]: with keep, those keep the entries of others, see kept_word). FILE stays as it is when
# the value sh gives NAME keeps every word: the rewrite would only put quotes around it or join
# blanks
remove_grub_parameters() (
    content="$(variable_content "$1" "$2" "" "" "" "${3:-}")"
    old_value="$(assigned_value "$(cat "$1")" "$2")"
    new_value="$(assigned_value "$content" "$2")"
    [[ "$(argument_words "$old_value")" != "$(argument_words "$new_value")" ]] || return 0
    replace_file "$1" "$content"
)

# The words of the kernel arguments TEXT, one per line
argument_words() {
    printf '%s\n' "$1" | awk '{ for (position = 1; position <= NF; position++) { print $position } }'
}

# /etc/default/grub gets the content of its copy FILE, when that one differs, and is kept first
copy_back_grub() {
    [[ "$(cat "$1")" != "$(cat "$GRUB")" ]] || return 0
    keep_original "$GRUB"
    replace_file "$GRUB" "$(cat "$1")"
}

set_grub_parameters() {
    if uses_grub_drop_in; then
        set_grub_drop_in_parameters
        return
    fi

    stop_on_grubby_init_words
    echo "==> Adjusting the kernel parameters in GRUB"
    keep_original "$GRUB"
    # Fedora and openSUSE set only GRUB_CMDLINE_LINUX; every grub.cfg generator also reads this one,
    # after it: the entries of others in the drm.edid_firmware= of GRUB_CMDLINE_LINUX go into ours,
    # and stay there for the recovery entries
    set_variable_arguments "$GRUB" GRUB_CMDLINE_LINUX_DEFAULT "" "$(grub_other_entries "$GRUB")"
    remove_grub_parameters "$GRUB" GRUB_CMDLINE_LINUX keep
    grep -E "${ASSIGNMENT_PREFIX}GRUB_CMDLINE_LINUX(_DEFAULT)?=" "$GRUB"
    apply_grub
}

# GRUB counts only with a tool that applies /etc/default/grub (see apply_grub): the file usually
# stays after GRUB was removed, for u-boot-menu, extlinux.conf or systemd-boot
uses_grub() {
    [[ -f "$GRUB" ]] && grub_tool_present
}

grub_tool_present() {
    command -v update-grub >/dev/null || command -v grubby >/dev/null || command -v grub2-mkconfig >/dev/null || command -v grub-mkconfig >/dev/null
}

# Stops with /etc/default/grub untouched, when no tool would apply it and no other boot setup was
# found, giving the parameters to add there by hand, with the entries of others it holds
stop_without_grub_tool() (
    parameters="$(merged_parameters "$(grub_other_entries "$GRUB")")"
    echo "Neither update-grub, grubby, grub2-mkconfig nor grub-mkconfig found to apply $GRUB, which stays as it is." >&2
    echo "Add to GRUB_CMDLINE_LINUX_DEFAULT there, then write grub.cfg again: $parameters" >&2
    exit 1
)

# The command that applies /etc/default/grub here (see uses_grub). Fedora keeps a boot entry per
# kernel in /boot/loader/entries, which grub2-mkconfig does not rewrite: grubby changes them.
apply_grub() {
    if command -v update-grub >/dev/null; then
        update-grub
        return
    fi

    if command -v grubby >/dev/null; then
        set_grubby_parameters
        return
    fi

    if command -v grub2-mkconfig >/dev/null; then
        grub2-mkconfig -o "$ROOT/boot/grub2/grub.cfg"
        return
    fi

    grub-mkconfig -o "$ROOT/boot/grub/grub.cfg"
}

# The words of the kernel arguments that grubby --update-kernel=ALL changes, one per line: those of
# the boot entries, as it lists them (args="..."), of GRUB_CMDLINE_LINUX in /etc/default/grub, and of
# the first line of /etc/kernel/cmdline, the only one it reads
grubby_words() {
    grubby --info=ALL | tr ' "' '\n\n'
    argument_words "$(assigned_value "$(cat "$GRUB")" GRUB_CMDLINE_LINUX)"
    argument_words "$(head -n 1 "$KERNEL_COMMAND_LINE" 2>/dev/null)"
}

# Among the words read, one per line: the video= words of others (not of this output, nor the
# video=OUTPUT:e of an output that our entries name), each once, in their order, on one line
other_video_words() (
    program='
        { others = add_entries($0, named, others) }
        /^video=/ && !seen[$0]++ { found[++count] = $0 }
        END {
            for (position = 1; position <= count; position++) { if (!is_ours(found[position], named)) { line = spaced(line, found[position]) } }
            print line
        }
    '

    awk "${ARGUMENT_VARIABLES[@]}" "$ARGUMENT_FUNCTIONS$program"
)

# The arguments of the boot entries, as grubby lists them (args="..."), the quotes as blanks
grubby_entry_arguments() {
    grubby --info=ALL | awk 'index($0, "args=") == 1' | tr '"' ' '
}

# grubby (grubby-bls) adds the parameters at the end of the arguments of each boot entry, after a --
# word there, which hands them to init: with such an entry, when grubby applies /etc/default/grub (see
# apply_grub), the script stops with nothing written, giving the parameters set_grubby_parameters adds
stop_on_grubby_init_words() (
    command -v update-grub >/dev/null && return
    command -v grubby >/dev/null || return 0
    has_init_words "$(grubby_entry_arguments)" || return 0
    parameters="$(merged_parameters "$(grubby_words | old_parameters others)")"
    stop_on_init_words "a boot entry that grubby --info=ALL lists, at whose end grubby adds them" "$parameters"
)

# Parameters of an earlier run go; ours come with the entries of the others. grubby (grubby-bls)
# drops every word with the key of a word it adds, so all the video= words for video=OUTPUT:e: those
# of others come again, in their order, before ours
set_grubby_parameters() (
    words="$(grubby_words)"
    old_parameters="$(echo "$words" | old_parameters old | sort | tr '\n' ' ')"
    parameters="$(merged_parameters "$(echo "$words" | old_parameters others)")"
    videos="$(echo "$words" | other_video_words)"
    [[ -z "$old_parameters" ]] || grubby --update-kernel=ALL --remove-args="${old_parameters% }"
    grubby --update-kernel=ALL --args="${videos:+$videos }$parameters"
)

# The kernel command line of the Raspberry Pi: one line in cmdline.txt
raspberry_command_line() (
    for file in "$ROOT/boot/firmware/cmdline.txt" "$ROOT/boot/cmdline.txt"; do
        [[ -f "$file" ]] || continue
        echo "$file"
        return
    done
)

# Debian's raspi-firmware writes cmdline.txt again at every update-initramfs (its z50-raspi-firmware
# hook there runs the one of /etc/kernel/postinst.d), ending it with what
# /etc/default/raspi-extra-cmdline holds; with no update-initramfs, no initrd, and the hook writes
# nothing. Raspberry Pi OS ships hooks at both places too, which only copy the initrd and read no
# raspi-extra-cmdline: its cmdline.txt is the user's
uses_raspi_firmware() {
    [[ -e "$RASPI_FIRMWARE_HOOK" ]] && grep -qs raspi-extra-cmdline "$RASPI_FIRMWARE_KERNEL_HOOK" && command -v update-initramfs >/dev/null
}

# The hook puts what raspi-extra-cmdline holds at the end of the line of cmdline.txt as it is
# (post_cmdline=$(cat ...)): its first line ends that line, and its other lines, comments too, come
# after it, where the firmware, which reads only the first line, does not see them. The parameters
# go on the first line; when that one is a comment, whose words would go to init with them, on a
# new line before it. The other lines stay as they are
set_raspi_extra_arguments() (
    program='
        FNR == 1 && /^[[:space:]]*#/ { print parameters("") }
        FNR == 1 && !/^[[:space:]]*#/ { $0 = rewritten($0, named, collect($0, named, ""), "add") }
        { print }
        END { if (!NR) { print parameters("") } }
    '

    content="$(awk "${ARGUMENT_VARIABLES[@]}" "$ARGUMENT_FUNCTIONS$program" "$RASPI_EXTRA_COMMAND_LINE")"
    replace_file "$RASPI_EXTRA_COMMAND_LINE" "$content"
)

# Whether the first line of cmdline.txt (FILE), the one the firmware reads, holds the parameters
is_raspberry_command_line_set() {
    holds_parameters "$(head -n 1 "$1")"
}

# The parameters go in raspi-extra-cmdline, and update-initramfs writes cmdline.txt (FILE) from it
set_raspi_firmware_parameters() {
    : >> "$RASPI_EXTRA_COMMAND_LINE"
    echo "==> Adjusting the kernel parameters in $RASPI_EXTRA_COMMAND_LINE"
    keep_original "$RASPI_EXTRA_COMMAND_LINE"
    set_raspi_extra_arguments
    cat "$RASPI_EXTRA_COMMAND_LINE"
    echo "==> Writing $1 again with update-initramfs"
    update-initramfs -u -k "$KERNEL_VERSION"
    cat "$1"
    is_raspberry_command_line_set "$1" && return
    stop_on_raspberry_command_line "$1"
}

# Stops on cmdline.txt (FILE), whose first line lacks the parameters, with the ones to add there: ours
# with the entries of others of the first lines of raspi-extra-cmdline, as the script wrote it, and
# of FILE
stop_on_raspberry_command_line() (
    parameters="$(merged_parameters "$({ head -n 1 "$RASPI_EXTRA_COMMAND_LINE"; head -n 1 "$1"; } | other_entries)")"
    echo "update-initramfs did not put the kernel parameters of $RASPI_EXTRA_COMMAND_LINE in $1, on its first line." >&2
    echo "Add them by hand to the first line of $1: $parameters" >&2
    exit 1
)

# cmdline.txt (FILE) of a Raspberry Pi
set_raspberry_parameters() {
    if uses_raspi_firmware; then
        set_raspi_firmware_parameters "$1"
        return
    fi

    set_command_line_parameters "$1"
}

# A file that holds only the command line (cmdline.txt, /etc/kernel/cmdline)
set_command_line_parameters() {
    echo "==> Adjusting the kernel parameters in $1"
    keep_original "$1"
    set_arguments "$1" "" "" first
    cat "$1"
}

# Debian's u-boot-menu writes extlinux.conf from /etc/default/u-boot at every kernel update
uses_uboot_menu() {
    [[ -f "$UBOOT_DEFAULTS" ]] && command -v u-boot-update >/dev/null
}

# The U_BOOT_PARAMETERS that u-boot-update reads: /etc/default/u-boot, then the conf.d fragments
# (-e skips a pattern that matched no file; sh only warns on a folder)
uboot_parameters() (
    script='U_BOOT_PARAMETERS=""
for file in "$@"; do [ -e "$file" ] && . "$file"; done
printf "%s" "$U_BOOT_PARAMETERS" >&3'
    sh -c "$script" sh "$UBOOT_DEFAULTS" "$ROOT"/usr/share/u-boot-menu/conf.d/*.conf "$ROOT"/etc/u-boot-menu/conf.d/*.conf 3>&1 >/dev/null
)

# u-boot-update 4 (Debian 13) takes the parameters from /etc/kernel/cmdline, root= aside, when
# U_BOOT_PARAMETERS is empty, and "ro quiet" only without that file
uboot_reads_command_line() {
    has_text "$KERNEL_COMMAND_LINE" && [[ -z "$(uboot_parameters)" ]]
}

# The entries of others in the drm.edid_firmware= of the U_BOOT_PARAMETERS that sh gives
# /etc/default/u-boot (see other_entries): also of a line that variable_content leaves as it is, or
# that sets the value on a condition, whose drm.edid_firmware= stays before ours
uboot_other_entries() {
    assigned_value "$(cat "$UBOOT_DEFAULTS")" U_BOOT_PARAMETERS | other_entries
}

# Where u-boot-update takes the parameters from gets them
set_uboot_source() {
    if uboot_reads_command_line; then
        set_command_line_parameters "$KERNEL_COMMAND_LINE"
        return
    fi

    echo "==> Adjusting the kernel parameters in $UBOOT_DEFAULTS"
    keep_original "$UBOOT_DEFAULTS"
    set_variable_arguments "$UBOOT_DEFAULTS" U_BOOT_PARAMETERS "$(uboot_default_parameters)" "$(uboot_other_entries)"
    grep -E "${ASSIGNMENT_PREFIX}U_BOOT_PARAMETERS=" "$UBOOT_DEFAULTS"
}

# What an empty U_BOOT_PARAMETERS of /etc/default/u-boot starts from: "ro quiet", which
# u-boot-update takes (${U_BOOT_PARAMETERS:-ro quiet}) when the value is still empty after the
# conf.d fragments, and which the parameters would take away; nothing when a fragment gives it a
# value (one that adds to it, U_BOOT_PARAMETERS="$U_BOOT_PARAMETERS console=..."), since
# u-boot-update takes no default then
uboot_default_parameters() (
    [[ -n "$(uboot_parameters)" ]] || echo "ro quiet"
)

EXTLINUX_APPEND='^[[:space:]]*[Aa][Pp][Pp][Ee][Nn][Dd][[:space:]]+'

# Whether extlinux.conf has append lines, and each holds the parameters (see holds_parameters)
extlinux_has_parameters() {
    awk -v append="$EXTLINUX_APPEND" -v firmware="$FIRMWARE_PATTERN" -v video=" $VIDEO_PARAMETER " -v video_name="video=${CONNECTOR}:" '
        # The words after the first -- go to init
        function kernel_part(line) {
            sub(/[[:space:]]--[[:space:]].*/, " ", line)
            return line
        }

        # LINE from its last drm.edid_firmware= word on, the only one the kernel keeps (the longest
        # match ends there), with a blank before it
        function last_firmware(line) {
            sub(/.*[[:space:]]drm\.edid_firmware=/, " drm.edid_firmware=", line)
            return line
        }

        # LINE from its last video= word of this output on, the only one the kernel keeps for it,
        # with a blank before it: a video= of the output before ours does no harm
        function last_video(line) {
            sub(".*[[:space:]]" video_name, " " video_name, line)
            return line
        }

        $0 ~ append { found++; line = kernel_part(" " $0 " "); if (last_firmware(line) !~ firmware || !index(last_video(line), video)) { missing++ } }
        END { exit !(found && !missing) }
    ' "$EXTLINUX" 2>/dev/null
}

# A conf.d fragment of u-boot-menu can set U_BOOT_PARAMETERS again: what u-boot-update wrote says
# whether the parameters got there
set_uboot_parameters() {
    set_uboot_source
    u-boot-update
    extlinux_has_parameters && return
    stop_on_uboot_update
}

# Stops on extlinux.conf, which lacks the parameters, with the ones to add by hand: ours with the
# entries of others where the script set them, then of the U_BOOT_PARAMETERS that u-boot-update reads
stop_on_uboot_update() (
    parameters="$(merged_parameters "$({ uboot_source_arguments; echo; uboot_parameters; } | other_entries)")"
    echo "u-boot-update did not put the kernel parameters in $EXTLINUX, ours as the last drm.edid_firmware= and the last video=$CONNECTOR: word: a fragment in /etc/u-boot-menu/conf.d or /usr/share/u-boot-menu/conf.d may set U_BOOT_PARAMETERS again, or add a drm.edid_firmware= or a video=$CONNECTOR: after ours." >&2
    echo "Add them by hand where U_BOOT_PARAMETERS is set last, then run u-boot-update: $parameters" >&2
    exit 1
)

# The kernel arguments where the script set them for u-boot-update (see set_uboot_source), comment
# lines aside
uboot_source_arguments() {
    if uboot_reads_command_line; then
        awk '!/^[[:space:]]*#/' "$KERNEL_COMMAND_LINE"
        return
    fi

    assigned_value "$(cat "$UBOOT_DEFAULTS")" U_BOOT_PARAMETERS
}

set_extlinux_parameters() {
    echo "==> Adjusting the kernel parameters in $EXTLINUX"
    grep -qE "$EXTLINUX_APPEND" "$EXTLINUX" || { echo "$EXTLINUX has no append line for the parameters: $PARAMETERS" >&2; exit 1; }
    keep_original "$EXTLINUX"
    set_arguments "$EXTLINUX" "$EXTLINUX_APPEND" ""
    grep -iE "$EXTLINUX_APPEND" "$EXTLINUX"
}

# Whether the systemd-boot entry starts Linux: memtest, Windows or an EFI shell have no linux line
is_linux_entry() {
    grep -qs '^linux[[:space:]]' "$1"
}

# The systemd-boot entries that start Linux
linux_entries() (
    for folder in "${LOADER_FOLDERS[@]}"; do
        for file in "$folder"/*.conf; do
            is_linux_entry "$file" || continue
            echo "$file"
        done
    done
)

# An entry with no options line gets one; systemd-boot joins the options lines of an entry, so the
# parameters go on the first one, before a -- of the others
set_entry_parameters() {
    echo "==> Adjusting the kernel parameters in $1"
    keep_original "$1"
    set_arguments "$1" '^options[[:space:]]+' 'options ' first
    grep '^options' "$1"
}

# kernel-install writes the entry of a new kernel from /etc/kernel/cmdline, and with no such file
# from the running command line, which lacks the parameters until the reboot: the running one goes
# there first (see write_running_command_line)
start_loader_command_line() {
    [[ ! -e "$KERNEL_COMMAND_LINE" ]] || return 0
    command -v kernel-install >/dev/null || return 0
    mkdir -p "$(dirname "$KERNEL_COMMAND_LINE")"
    write_running_command_line
}

# Every systemd-boot entry that starts Linux, and /etc/kernel/cmdline, which kernel-install reads
# for new kernels
set_loader_parameters() (
    start_loader_command_line
    for folder in "${LOADER_FOLDERS[@]}"; do
        for file in "$folder"/*.conf; do
            is_linux_entry "$file" || continue
            set_entry_parameters "$file"
        done
    done

    [[ -f "$KERNEL_COMMAND_LINE" ]] || return 0
    set_command_line_parameters "$KERNEL_COMMAND_LINE"
)

# Remove earlier parameters of this setup, which its JSON configuration keeps as quoted strings,
# and add the new ones
set_kernelstub_parameters() (
    words="$(tr '"' '\n' < "$KERNELSTUB_CONFIGURATION")"
    parameters="$(merged_parameters "$(echo "$words" | old_parameters others)")"
    stop_on_kernelstub_init_words "$words" "$parameters"
    echo "==> Adjusting the kernel parameters with kernelstub"
    keep_original "$KERNELSTUB_CONFIGURATION"
    old_parameters="$(echo "$words" | old_parameters old | sort | tr '\n' ' ')"
    [[ -z "$old_parameters" ]] || kernelstub -d "${old_parameters% }"
    kernelstub -a "$parameters"
)

# kernelstub -a adds the parameters at the end of the kernel options of its configuration (WORDS
# PARAMETERS: WORDS its quoted strings, one per line), after a -- word there, which hands them to
# init: then the script stops with nothing written, giving the parameters it would add
stop_on_kernelstub_init_words() {
    has_init_words "$1" || return 0
    stop_on_init_words "the kernel options of $KERNELSTUB_CONFIGURATION, at whose end kernelstub adds them" "$2"
}

uses_kernelstub() {
    [[ -f "$KERNELSTUB_CONFIGURATION" ]] && command -v kernelstub >/dev/null
}

set_kernel_parameters() (
    if [[ -f "$ARMBIAN_ENVIRONMENT" ]]; then
        set_armbian_parameters
        return
    fi

    command_line="$(raspberry_command_line)"
    entries="$(linux_entries)"
    if [[ -n "$command_line" ]]; then
        set_raspberry_parameters "$command_line"
        return
    fi

    if uses_kernelstub; then
        set_kernelstub_parameters
        return
    fi

    # Fedora's GRUB also reads entries in /boot/loader/entries: only systemd-boot itself says it is used
    if [[ -n "$entries" ]] && booted_from_systemd_boot; then
        set_loader_parameters
        return
    fi

    if uses_grub; then
        set_grub_parameters
        return
    fi

    if uses_uboot_menu; then
        set_uboot_parameters
        return
    fi

    if [[ -f "$EXTLINUX" ]]; then
        set_extlinux_parameters
        return
    fi

    if [[ -n "$entries" ]]; then
        set_loader_parameters
        return
    fi

    if [[ -f "$GRUB" ]]; then
        stop_without_grub_tool
    fi

    parameters="$(running_parameters)"
    echo "No boot setup found (armbianEnv.txt, cmdline.txt, kernelstub, GRUB, U-Boot or systemd-boot): I do not know where to put the kernel parameters." >&2
    echo "Add to the kernel command line: $parameters" >&2
    exit 1
)

# The parameters with the entries of others of the running command line, which holds what the boot
# setup gives the kernel, for a command line the script does not write
running_parameters() (
    [[ ! -r "$ROOT/proc/cmdline" ]] || entries="$(other_entries < "$ROOT/proc/cmdline")"
    merged_parameters "${entries:-}"
)

booted_from_uki() {
    [[ -f "$STUB_INFORMATION" ]]
}

# The variable holds attributes, then the name in UTF-16: without the zero bytes it reads as text
booted_from_systemd_boot() {
    tr -d '\000' 2>/dev/null < "$LOADER_INFORMATION" | grep -q systemd-boot
}

# mkinitcpio builds a UKI when a preset sets PRESET_uki=
mkinitcpio_builds_uki() {
    command -v mkinitcpio >/dev/null && grep -qsE '^[[:space:]]*[A-Za-z0-9_]+_uki=' "$ROOT"/etc/mkinitcpio.d/*.preset
}

# Where kernel-install (systemd 255 and later) looks for its configuration, first to last
KERNEL_INSTALL_FOLDERS=("$ROOT/etc/kernel" "$ROOT/run/kernel" "$ROOT/usr/local/lib/kernel" "$ROOT/usr/lib/kernel")

# The install.conf that kernel-install reads: the first one found in its folders
kernel_install_configuration() (
    for folder in "${KERNEL_INSTALL_FOLDERS[@]}"; do
        [[ -f "$folder/install.conf" ]] || continue
        echo "$folder/install.conf"
        return
    done
)

# The install.conf.d/*.conf files that kernel-install reads after it, one per line, in byte order of
# their names: of a name in several folders, only the one of the first folder
kernel_install_drop_ins() (
    for folder in "${KERNEL_INSTALL_FOLDERS[@]}"; do
        for file in "$folder"/install.conf.d/*.conf; do
            [[ -f "$file" ]] || continue
            printf '%s\t%s\n' "$(basename "$file")" "$file"
        done
    done | awk -F '\t' '!seen[$1]++' | sort | awk -F '\t' '{ print $2 }'
)

# The layout= that kernel-install takes: the last one of its files, without quotes or blanks
kernel_install_layout() (
    { kernel_install_configuration; kernel_install_drop_ins; } | while IFS= read -r file; do
        cat "$file"
        echo
    done | awk -v quotes="\"'" '/^[[:space:]]*layout=/ { layout = substr($0, index($0, "=") + 1) } END { gsub("[" quotes "[:space:]]", "", layout); print layout }'
)

# kernel-install builds a UKI with layout=uki
kernel_install_builds_uki() {
    command -v kernel-install >/dev/null && [[ "$(kernel_install_layout)" == uki ]]
}

# A UKI that came built, such as Fedora's kernel-uki-virt: its initrd and command line are inside
uses_prebuilt_uki() {
    booted_from_uki && ! mkinitcpio_builds_uki && ! kernel_install_builds_uki
}

stop_on_prebuilt_uki() {
    uses_prebuilt_uki || return 0
    echo "This machine boots a UKI that it did not build (a distribution's ready kernel, such as Fedora's kernel-uki-virt):" >&2
    echo "the boot image and the kernel command line are inside it, so the EDID cannot be added. Nothing was changed." >&2
    echo "Install a kernel that builds its own boot image, or use an HDMI dummy plug." >&2
    exit 1
}

# A preset option of mkinitcpio that gives the UKI a command line of its own: --cmdline FILE, which
# it then reads alone (no /etc/kernel/cmdline, no /etc/cmdline.d), or --no-cmdline (an extended
# regular expression)
PRESET_COMMAND_LINE='^[[:space:]]*[A-Za-z0-9_]+_options=.*--(no-)?cmdline'

stop_on_preset_command_line() (
    booted_from_uki || return 0
    mkinitcpio_builds_uki || return 0
    grep -qsE "$PRESET_COMMAND_LINE" "$ROOT"/etc/mkinitcpio.d/*.preset || return 0
    parameters="$(running_parameters)"
    echo "A mkinitcpio preset gives the UKI a command line of its own (--cmdline or --no-cmdline in its options):" >&2
    grep -lsE "$PRESET_COMMAND_LINE" "$ROOT"/etc/mkinitcpio.d/*.preset | sed 's/^/    /' >&2
    echo "mkinitcpio does not read /etc/kernel/cmdline or /etc/cmdline.d for it. Nothing was changed." >&2
    echo "Add to the command line that preset gives, then run mkinitcpio -P: $parameters" >&2
    exit 1
)

# The image of the kernel VERSION, which kernel-install builds a UKI from and which tells an
# installed kernel from a folder of /usr/lib/modules that a removed one left: /usr/lib/modules/
# VERSION/NAME, or /boot/NAME-VERSION where the distribution keeps it only there (Debian, Ubuntu),
# NAME being vmlinuz, or by architecture Image (arm64 and riscv64: openSUSE), vmlinux (ppc64le),
# image (s390x) or zImage (32-bit ARM: openSUSE); the first one found, vmlinuz first
kernel_image() (
    for name in vmlinuz Image vmlinux image zImage; do
        for file in "$ROOT/usr/lib/modules/$1/$name" "$ROOT/boot/$name-$1"; do
            [[ -f "$file" ]] || continue
            echo "$file"
            return
        done
    done
)

stop_without_kernel_image() {
    booted_from_uki || return 0
    mkinitcpio_builds_uki && return 0
    [[ -z "$(kernel_image "$KERNEL_VERSION")" ]] || return 0
    echo "No kernel $KERNEL_VERSION for kernel-install to build the UKI from: neither $ROOT/usr/lib/modules/$KERNEL_VERSION/NAME nor $ROOT/boot/NAME-$KERNEL_VERSION exists, NAME being vmlinuz, Image, vmlinux, image or zImage. Nothing was changed." >&2
    exit 1
}

# Whether the file exists and holds a line that is neither blank nor a comment
has_text() {
    grep -qsE '^[[:space:]]*[^#[:space:]]' "$1"
}

# mkinitcpio joins /etc/kernel/cmdline (when it is a file) and then the *.conf files of
# /etc/cmdline.d and its folders, in sort -V order, into the UKI command line; it reads the running one only with no
# such file at all. The kernel keeps the last drm.edid_firmware=, so with that folder ours goes in
# a file of its own there, which comes last.
uses_command_line_folder() {
    mkinitcpio_builds_uki && [[ -d "$COMMAND_LINE_FOLDER" ]]
}

# The files of /etc/cmdline.d that mkinitcpio reads, ours aside, in its order (see version_order): the
# ones before ours (PLACE before), after it (after) or all of them (all). They are what its find
# -xtype f lists, the regular files named *.conf there and in its folders, also through a link to a
# file (not into a linked folder); ours, there or not, marks the place
other_command_line_files() (
    place=before
    {
        echo "$COMMAND_LINE_DROP_IN"
        listed_command_line_files
    } | version_order | while IFS= read -r file; do
        [[ "$file" != "$COMMAND_LINE_DROP_IN" ]] || { place=after; continue; }
        [[ "$1" != all && "$1" != "$place" ]] || echo "$file"
    done
)

# What find lists in /etc/cmdline.d (see other_command_line_files), our file and its old name aside
listed_command_line_files() (
    find "$COMMAND_LINE_FOLDER" \( -type f -o -type l \) -name '*.conf' | while IFS= read -r file; do
        [[ -f "$file" ]] || continue
        [[ "$file" != "$COMMAND_LINE_DROP_IN" && "$file" != "$OLD_COMMAND_LINE_DROP_IN" ]] || continue
        echo "$file"
    done
)

# The lines read, one at least (our file marks the place), in the order of sort -V (GNU's
# filevercmp): the names without their suffix (the (\.[A-Za-z~][A-Za-z0-9~]*)* at the end, after the
# first character) compared first, then whole. Each goes by text and number parts in turn: in text,
# ~ first, then the end of the text (a digit), the letters and the other characters, each in byte
# order; numbers by value. Names that compare equal (a01.conf and a1.conf) go in byte order:
# mkinitcpio, with sort -u, reads only one of them, the one find lists first. awk and sort read
# bytes, as sort does there (mkinitcpio runs it with LC_ALL=C.UTF-8, where filevercmp compares
# bytes)
version_order() (
    program='
        function rank(character) {
            if (character == "~") { return "1" }
            if (character ~ /[A-Za-z]/) { return "3" }
            return "4"
        }

        # A key whose byte order is that order: each text part, by character after its rank, a 2 for
        # its end, then the number after it, leading zeros aside, after its length; a 2 at the end.
        # No key starts another one
        function key(text,    result, number) {
            while (text != "") {
                while (text ~ /^[^0-9]/) {
                    result = result rank(substr(text, 1, 1)) substr(text, 1, 1)
                    text = substr(text, 2)
                }

                number = ""
                while (text ~ /^[0-9]/) {
                    number = number substr(text, 1, 1)
                    text = substr(text, 2)
                }

                sub(/^0+/, "", number)
                result = result "2" sprintf("%03d", length(number)) number
            }

            return result "2"
        }

        function prefix(text) {
            match(substr(text, 2), /(\.[A-Za-z~][A-Za-z0-9~]*)*$/)
            return substr(text, 1, RSTART)
        }

        # The key, the line for names that compare equal, and the number of the line, after a tab
        { print key(prefix($0)) key($0) $0 "\t" NR }
    '

    while IFS= read -r line; do
        lines+=("$line")
    done

    printf '%s\n' "${lines[@]}" | LC_ALL=C awk "$program" | LC_ALL=C sort | awk -F '\t' '{ print $NF }' | while IFS= read -r number; do
        echo "${lines[number - 1]}"
    done
)

# The entries of others in the drm.edid_firmware= words of /etc/kernel/cmdline, read in FILE (see
# copy_kernel_command_line), and the files of /etc/cmdline.d (their lines without # at the start, as
# mkinitcpio reads them), each once, as a comma list. Ours come right after /etc/kernel/cmdline: the
# entries it held are there on a new run. Each file is read with every line ended, as mkinitcpio
# reads them: the last line of a file without a line break at its end stays apart from the next file
command_line_folder_entries() (
    program='
        /^[^#]/ { for (position = 1; position <= NF; position++) { others = add_entries($position, named, others) } }
        END { print others }
    '

    {
        printf '%s\n' "$1" "$COMMAND_LINE_DROP_IN" "$OLD_COMMAND_LINE_DROP_IN"
        other_command_line_files all
    } | while IFS= read -r file; do
        [[ ! -e "$file" ]] || awk '{ print }' "$file"
    done | awk "${ARGUMENT_VARIABLES[@]}" "$ARGUMENT_FUNCTIONS$program"
)

# Whether /etc/kernel/cmdline starts from the running command line: with no other file of
# /etc/cmdline.d (OTHERS) and no text in it, with ours alone, the UKI would lose it
starts_from_running_command_line() {
    [[ -z "$1" ]] && ! has_text "$KERNEL_COMMAND_LINE"
}

# The running command line goes in /etc/kernel/cmdline first when it starts from it (OTHERS, see
# starts_from_running_command_line)
start_kernel_command_line() {
    starts_from_running_command_line "$1" || return 0
    write_running_command_line
}

# /etc/kernel/cmdline as start_kernel_command_line leaves it (OTHERS FILE), in FILE: the running
# command line after its lines but blank ones, when it starts from it; else as it is, empty with no
# such file. The checks read it there, so that a stop leaves /etc/kernel/cmdline untouched
copy_kernel_command_line() (
    [[ ! -e "$KERNEL_COMMAND_LINE" ]] || cp "$KERNEL_COMMAND_LINE" "$2"
    : >> "$2"
    starts_from_running_command_line "$1" || return 0
    command_line="$(running_command_line)"
    content="$(awk NF "$2"; printf '%s\n' "$command_line")"
    printf '%s\n' "$content" > "$2"
)

# Where the words that mkinitcpio reads before our file of /etc/cmdline.d come from, for a stop
# (OTHERS, see starts_from_running_command_line): the running command line, when /etc/kernel/cmdline
# would start from it
words_before_drop_in_source() {
    starts_from_running_command_line "$1" || { echo "$KERNEL_COMMAND_LINE or a file of $COMMAND_LINE_FOLDER, which mkinitcpio reads before $COMMAND_LINE_DROP_IN"; return; }
    echo "the running command line, $ROOT/proc/cmdline, which $KERNEL_COMMAND_LINE would start from"
}

# Our words of an earlier run, and the drm.edid_firmware= of others, whose entries ours now holds,
# leave /etc/kernel/cmdline
remove_kernel_command_line_parameters() {
    [[ -e "$KERNEL_COMMAND_LINE" ]] || return 0
    echo "==> Removing earlier kernel parameters from $KERNEL_COMMAND_LINE"
    keep_original "$KERNEL_COMMAND_LINE"
    set_arguments "$KERNEL_COMMAND_LINE" "" "" first ""
    cat "$KERNEL_COMMAND_LINE"
}

# The lines that mkinitcpio will read before our file of /etc/cmdline.d, comments aside: those of
# /etc/kernel/cmdline, read in FILE (see copy_kernel_command_line), once our words and the
# drm.edid_firmware= of others leave it (see remove_kernel_command_line_parameters), then those of
# the other files there (see COMMAND_LINE_DROP_IN)
command_line_before_drop_in() (
    arguments_content "$1" "" "" first "" | awk '/^[^#]/'
    other_command_line_files before | while IFS= read -r file; do
        awk '/^[^#]/' "$file"
    done
)

# The lines that mkinitcpio will read after our file of /etc/cmdline.d, comments aside: those of the
# files there that sort after it (zz_mine.conf, zz/mine.conf)
command_line_after_drop_in() (
    other_command_line_files after | while IFS= read -r file; do
        awk '/^[^#]/' "$file"
    done
)

# The files of /etc/cmdline.d after ours that hold a drm.edid_firmware= or a video= of the output
# outside comments, one per line, indented
overriding_files_after_drop_in() (
    other_command_line_files after | while IFS= read -r file; do
        awk -v words="(^|[[:space:]])(drm[.]edid_firmware=|video=${CONNECTOR}:)" '/^[^#]/ && $0 ~ words { found++ } END { exit !found }' "$file" || continue
        echo "    $file"
    done
)

# Stops on the files of /etc/cmdline.d after ours (FILES PARAMETERS: FILES as
# overriding_files_after_drop_in lists them) that add a drm.edid_firmware= or a video= of the output
# after ours, which the kernel would keep in its place
stop_on_later_command_line_files() {
    echo "mkinitcpio would not pass the kernel parameters: a file of $COMMAND_LINE_FOLDER read after $COMMAND_LINE_DROP_IN adds a drm.edid_firmware= or a video=$CONNECTOR: after ours:" >&2
    echo "$1" >&2
    echo "Put them by hand in place of that one (they hold the entries of a drm.edid_firmware=), then run mkinitcpio -P: $2" >&2
    exit 1
}

# Our file in /etc/cmdline.d holds only the parameters, with the entries of others of every file
# mkinitcpio reads; under its old name it goes. A -- word before it would hand them to init, and a
# drm.edid_firmware= of a file read after it (before a -- there) would take its place. The checks
# read /etc/kernel/cmdline in a copy, as it will start (see copy_kernel_command_line), in a folder of
# their own: when they stop, nothing was written. Ours is written whole first, so that a failed write
# loses none of the entries of others that the old one and /etc/kernel/cmdline hold
set_command_line_folder_parameters() (
    others="$(other_command_line_files all)"
    copy="$(mktemp -d "${TMPDIR:-/tmp}/install-edid.XXXXXX")"
    trap 'rm -rf "$copy"' EXIT
    copy_kernel_command_line "$others" "$copy/cmdline"
    parameters="$(merged_parameters "$(command_line_folder_entries "$copy/cmdline")")"
    before="$(command_line_before_drop_in "$copy/cmdline")"
    after="$(command_line_after_drop_in)"
    later_files="$(overriding_files_after_drop_in)"
    holds_parameters "$before $parameters" || stop_on_init_words "$(words_before_drop_in_source "$others")" "$parameters" "mkinitcpio -P"
    holds_parameters "$before $parameters $after" || stop_on_later_command_line_files "$later_files" "$parameters"
    start_kernel_command_line "$others"
    echo "==> Adjusting the kernel parameters in $COMMAND_LINE_DROP_IN"
    replace_file "$COMMAND_LINE_DROP_IN" "$parameters"
    cat "$COMMAND_LINE_DROP_IN"
    rm -f "$OLD_COMMAND_LINE_DROP_IN"
    remove_kernel_command_line_parameters
)

# /etc/kernel/cmdline, which holds no text but blanks and comments, gets the running command line
# after its comment lines; the command line is read first so that a failure leaves nothing behind.
# A file that was there is kept as cmdline.before-edid; with no file, cmdline.absent-before-edid
# says the script wrote it
write_running_command_line() (
    command_line="$(running_command_line)"
    [[ -e "$KERNEL_COMMAND_LINE" ]] || : > "$KERNEL_COMMAND_LINE.absent-before-edid"
    [[ ! -e "$KERNEL_COMMAND_LINE" ]] || keep_original "$KERNEL_COMMAND_LINE"
    : >> "$KERNEL_COMMAND_LINE"
    content="$(awk NF "$KERNEL_COMMAND_LINE"; printf '%s\n' "$command_line")"
    replace_file "$KERNEL_COMMAND_LINE" "$content"
)

# The UKI command line comes from our file in /etc/cmdline.d for mkinitcpio with that folder, else
# from /etc/kernel/cmdline; without one there (no file, or only blanks and comments), from the
# running one
set_uki_parameters() {
    mkdir -p "$(dirname "$KERNEL_COMMAND_LINE")"
    if uses_command_line_folder; then
        set_command_line_folder_parameters
        return
    fi

    if has_text "$KERNEL_COMMAND_LINE"; then
        set_command_line_parameters "$KERNEL_COMMAND_LINE"
        return
    fi

    write_running_command_line
    set_command_line_parameters "$KERNEL_COMMAND_LINE"
}

# What the boot loader added (BOOT_IMAGE=, initrd=) is not part of a UKI command line
running_command_line() (
    [[ -r "$ROOT/proc/cmdline" ]] || { echo "Cannot read $ROOT/proc/cmdline, the running command line, to start /etc/kernel/cmdline from." >&2; exit 1; }
    program='
        {
            for (position = 1; position <= NF; position++) {
                if ($position ~ /^(BOOT_IMAGE|initrd)=/) { continue }
                line = line separator $position
                separator = " "
            }

            print line
        }
    '

    awk "$program" "$ROOT/proc/cmdline"
)

build_uki() {
    echo "==> Building the UKI"
    if mkinitcpio_builds_uki; then
        mkinitcpio -P
        return
    fi

    build_kernel_install_ukis
}

# The kernels other than the running one that kernel-install builds a UKI for, in byte order: every
# folder of /usr/lib/modules
other_kernel_versions() (
    shopt -s nullglob
    for folder in "$ROOT"/usr/lib/modules/*/; do
        version="$(basename "$folder")"
        [[ "$version" != "$KERNEL_VERSION" ]] || continue
        echo "$version"
    done
)

# initramfs-tools (Debian, Ubuntu) builds the initrd outside kernel-install, which only takes it in;
# dracut and mkinitcpio build it inside, as plugins of kernel-install
builds_initrd_outside_kernel_install() {
    command -v update-initramfs >/dev/null
}

# The initrd that update-initramfs built for the kernel VERSION, nothing when there is none.
# kernel-install add takes it as its third argument: upstream kernel-install looks for no
# /boot/initrd.img-VERSION, and Debian's 55-initrd.install would take the one there as it is
initramfs_tools_initrd() (
    builds_initrd_outside_kernel_install || return 0
    initrd="$ROOT/boot/initrd.img-$1"
    [[ ! -e "$initrd" ]] || echo "$initrd"
)

# The initrd of the running kernel gets the EDID before kernel-install puts it in the UKI, and before
# the command line changes, so that a failed check leaves the boot setup untouched
build_running_initrd() {
    builds_initrd_outside_kernel_install || return 0
    build_boot_image
    check_boot_image
}

# The running kernel comes first, and a failure stops the script: it is the one that holds the EDID
# for sure at the next boot
build_running_kernel_uki() (
    image="$(kernel_image "$KERNEL_VERSION")"
    initrd="$(initramfs_tools_initrd "$KERNEL_VERSION")"
    kernel-install add "$KERNEL_VERSION" "$image" ${initrd:+"$initrd"}
)

# The newest kernel boots first and may be an update that waits for the reboot, so it gets the new
# command line too. A folder of /usr/lib/modules with no kernel image is what a removed kernel left
# (modules built outside its package), and an old kernel may no longer build (see
# build_boot_image): each gets a note and no UKI, and the others still get theirs
build_other_kernel_ukis() (
    for version in $(other_kernel_versions); do
        image="$(kernel_image "$version")"
        [[ -n "$image" ]] || { echo "    No kernel image for $version, neither $ROOT/usr/lib/modules/$version/NAME nor $ROOT/boot/NAME-$version, NAME being vmlinuz, Image, vmlinux, image or zImage (a removed kernel left its modules): no UKI to build."; continue; }
        ! builds_initrd_outside_kernel_install || update-initramfs -u -k "$version" || { echo "    update-initramfs could not build the initrd of $version: no UKI to build."; continue; }
        initrd="$(initramfs_tools_initrd "$version")"
        kernel-install add "$version" "$image" ${initrd:+"$initrd"} || echo "    kernel-install could not build the UKI of $version: it keeps the command line it had."
    done
)

build_kernel_install_ukis() {
    build_running_kernel_uki
    build_other_kernel_ukis
}

# A UKI holds the initrd and the command line: set the command line first, then build it
install_in_boot() {
    if booted_from_uki; then
        build_running_initrd
        set_uki_parameters
        build_uki
        return
    fi

    update_boot_image
    set_kernel_parameters
}

# The kernel parameters TEXT as words of a list of the Nix language, each in quotes
nix_list() {
    printf '%s\n' "$1" | awk '{ for (position = 1; position <= NF; position++) { list = list " \"" $position "\"" } } END { print "[" list " ]" }'
}

# NixOS writes its boot entries again at every nixos-rebuild, from its configuration: the parameters
# and the EDID go there, by hand
stop_on_nixos() (
    [[ -e "$ROOT/etc/NIXOS" ]] || return 0
    parameters="$(running_parameters)"
    echo "This is NixOS: nixos-rebuild writes the boot entries again from its configuration. Nothing was changed." >&2
    echo "Copy the EDID next to the configuration: sudo cp $EDID_SOURCE /etc/nixos/virtual-monitor.bin" >&2
    echo "Then add these lines to /etc/nixos/configuration.nix (the parameters into its boot.kernelParams, when it has one), run sudo nixos-rebuild boot and reboot:" >&2
    echo "  boot.kernelParams = $(nix_list "$parameters");" >&2
    echo '  hardware.firmware = [ (pkgs.runCommand "virtual-monitor-edid" { } "mkdir -p $out/lib/firmware/edid && cp ${./virtual-monitor.bin} $out/lib/firmware/edid/virtual-monitor.bin") ];' >&2
    exit 1
)

# The kernel parameters TEXT as the options of rpm-ostree kargs that append them
appended_arguments() {
    printf '%s\n' "$1" | awk '{ for (position = 1; position <= NF; position++) { line = line " --append=" $position } } END { print substr(line, 2) }'
}

# An ostree system (Fedora Silverblue, Kinoite, CoreOS...) has /usr read-only, and rpm-ostree writes
# its boot entries. The kernel looks for firmware first in the folder of firmware_class.path=, then in
# /lib/firmware/updates and /lib/firmware: the EDID goes in /etc/firmware, and rpm-ostree
# initramfs-etc puts it in the boot image
stop_on_ostree() (
    [[ -e "$ROOT/run/ostree-booted" ]] || return 0
    parameters="$(running_parameters)"
    echo "This system boots an ostree deployment (Fedora Silverblue, Kinoite...): /usr is read-only, and rpm-ostree writes the boot entries. Nothing was changed." >&2
    echo "Put the EDID in /etc/firmware, where the kernel looks with firmware_class.path=, add it to the boot image and set the kernel parameters, then reboot:" >&2
    echo "  sudo mkdir -p /etc/firmware/edid" >&2
    echo "  sudo cp $EDID_SOURCE /etc/firmware/edid/virtual-monitor.bin" >&2
    echo "  sudo rpm-ostree initramfs-etc --track=/etc/firmware/edid/virtual-monitor.bin" >&2
    echo "  sudo rpm-ostree kargs $(appended_arguments "firmware_class.path=/etc/firmware $parameters")" >&2
    exit 1
)

# The copy of an earlier version in /usr/lib goes, unless it is the new one (/lib links to /usr/lib)
remove_old_edid() (
    [[ -e "$OLD_EDID" && ! "$OLD_EDID" -ef "$EDID_TARGET" ]] || return 0
    rm -f "$OLD_EDID"
)

[[ -f "$EDID_SOURCE" ]] || { echo "$EDID_SOURCE not found" >&2; exit 1; }
[[ "$(wc -c < "$EDID_SOURCE")" -eq 256 ]] || { echo "$EDID_SOURCE is not 256 bytes; it does not look like an EDID." >&2; exit 1; }
stop_on_nixos
stop_on_ostree

KERNEL_VERSION="$(uname -r)"
stop_on_prebuilt_uki
stop_on_preset_command_line
stop_without_kernel_image

echo "==> Copying the EDID to $EDID_TARGET"
mkdir -p "$(dirname "$EDID_TARGET")"
install -m 644 "$EDID_SOURCE" "$EDID_TARGET"
remove_old_edid

echo "==> Adding the EDID to the boot image (kernel $KERNEL_VERSION)"
# The boot image hooks of earlier versions, which used edid/ultrawide.bin
rm -f "$ROOT/etc/dracut.conf.d/90-edid-ultrawide.conf" "$ROOT/etc/initramfs-tools/hooks/edid-ultrawide"
# The hook goes wherever the tool that builds the image reads it; the folder may not exist yet
if command -v dracut >/dev/null; then
    mkdir -p "$ROOT/etc/dracut.conf.d"
    echo "install_items+=\" /lib/firmware/$EDID_RELATIVE \"" > "$ROOT/etc/dracut.conf.d/90-edid-virtual-monitor.conf"
fi

if command -v mkinitcpio >/dev/null; then
    mkdir -p "$ROOT/etc/mkinitcpio.conf.d"
    echo "FILES+=(/lib/firmware/$EDID_RELATIVE)" > "$ROOT/etc/mkinitcpio.conf.d/virtual-monitor.conf"
fi

if command -v update-initramfs >/dev/null; then
    mkdir -p "$ROOT/etc/initramfs-tools/hooks"
    cat > "$ROOT/etc/initramfs-tools/hooks/edid-virtual-monitor" <<'EOF'
#!/bin/sh
PREREQ=""
prereqs() { echo "$PREREQ"; }
case "$1" in prereqs) prereqs; exit 0 ;; esac
mkdir -p "${DESTDIR}/lib/firmware/edid"
cp /lib/firmware/edid/virtual-monitor.bin "${DESTDIR}/lib/firmware/edid/"
EOF
    chmod 755 "$ROOT/etc/initramfs-tools/hooks/edid-virtual-monitor"
fi

install_in_boot

# An EDID set without reboot (set-edid.sh) would replace this one again at every boot
bash "$SCRIPT_FOLDER/set-edid.sh" --reset

echo
echo "Done: $CONNECTOR gets the virtual monitor at the next boot. Reboot with: sudo reboot"
echo "Then: virtual-monitor --list"
