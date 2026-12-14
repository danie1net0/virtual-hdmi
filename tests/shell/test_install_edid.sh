#!/usr/bin/env bash
# Tests scripts/install-edid.sh with the system root in a temporary folder.
source "$(dirname "$0")/lib.sh"

SCRIPT="$PROJECT/scripts/install-edid.sh"
EDID="$PROJECT/edid/virtual-monitor.bin"
PARAMETERS="drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin video=HDMI-A-1:e"
# The two parameters; our entry comes first in drm.edid_firmware=, the entries of others after it
FIRMWARE="drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin"
VIDEO="video=HDMI-A-1:e"
KERNEL_VERSION="6.1.0-test"
# The script lists the files of /etc/cmdline.d and its folders with find
ln -s "$(command -v find)" "$TOOLS_FOLDER/find"
# The runs start with no LC_ALL, as on most machines; the cases about it set one
unset LC_ALL
# A locale that does not sort in byte order (it puts 99_custom.cfg before 99-virtual-monitor.cfg), where
# the machine has one; else C, where the cases about it pass all the same
COLLATING_LOCALE=C
# grep reads the whole list: with -q it would stop early, and pipefail would fail on locale's SIGPIPE
locale -a 2>/dev/null | grep -iE '^en_US\.utf-?8$' >/dev/null && COLLATING_LOCALE=en_US.UTF-8

# Armbian kernel and tools (initramfs-tools); the EDID shows up in the image
armbian() {
    new_case
    mkdir -p "$ROOT/boot" "$ROOT/etc/initramfs-tools/hooks"
    printf 'verbosity=1\n%s\nrootdev=UUID=abc\n' "$1" > "$ROOT/boot/armbianEnv.txt"
    stub uname "echo $KERNEL_VERSION"
    stub update-initramfs
    stub lsinitramfs 'echo lib/firmware/edid/virtual-monitor.bin'
}

# dracut and GRUB applied with update-grub
grub() {
    new_case
    mkdir -p "$ROOT/etc/default" "$ROOT/etc/dracut.conf.d"
    printf 'GRUB_TIMEOUT=5\nGRUB_CMDLINE_LINUX_DEFAULT="%s"\n' "$1" > "$ROOT/etc/default/grub"
    stub uname "echo $KERNEL_VERSION"
    stub dracut
    stub lsinitrd 'echo lib/firmware/edid/virtual-monitor.bin'
    stub update-grub
}

# Debian and Ubuntu: GRUB with a grub.d file that sets the command line again
grub_drop_in() {
    grub "$1"
    mkdir -p "$ROOT/etc/default/grub.d"
    printf 'GRUB_CMDLINE_LINUX_DEFAULT="console=tty1"\n' > "$ROOT/etc/default/grub.d/50-cloudimg-settings.cfg"
    DROP_IN="$ROOT/etc/default/grub.d/99-virtual-monitor.cfg"
}

# What update-grub reads: /etc/default/grub, then each grub.d file in byte order, the order of its
# sh (dash) whatever the locale
grub_command_line() {
    (
        LC_ALL=C
        source "$ROOT/etc/default/grub"
        for file in "$ROOT"/etc/default/grub.d/*.cfg; do
            source "$file"
        done

        echo "$GRUB_CMDLINE_LINUX_DEFAULT"
    )
}

# The arguments that GRUB gives the kernel: GRUB_CMDLINE_LINUX, then GRUB_CMDLINE_LINUX_DEFAULT, as
# update-grub reads them
grub_kernel_line() {
    (
        LC_ALL=C
        GRUB_CMDLINE_LINUX=""
        source "$ROOT/etc/default/grub"
        for file in "$ROOT"/etc/default/grub.d/*.cfg; do
            [[ ! -e "$file" ]] || source "$file"
        done

        echo "$GRUB_CMDLINE_LINUX $GRUB_CMDLINE_LINUX_DEFAULT"
    )
}

# Booted from a UKI: systemd-stub left StubInfo; the boot loader added BOOT_IMAGE= and initrd=; the
# kernel is in /usr/lib/modules
uki() {
    new_case
    mkdir -p "$ROOT/sys/firmware/efi/efivars" "$ROOT/proc" "$ROOT/usr/lib/modules/$KERNEL_VERSION"
    : > "$ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"
    : > "$ROOT/sys/firmware/efi/efivars/StubInfo-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f"
    echo "root=UUID=abc BOOT_IMAGE=/vmlinuz rw initrd=\\initramfs.img quiet my.initrd=keep" > "$ROOT/proc/cmdline"
    stub uname "echo $KERNEL_VERSION"
}

# Pop!_OS: kernelstub (systemd-boot) and initramfs-tools; the configuration keeps the options in JSON
pop() {
    new_case
    mkdir -p "$ROOT/etc/kernelstub" "$ROOT/etc/initramfs-tools/hooks"
    printf '{"user": {"kernel_options": ["quiet", "splash"%s]}}\n' "$1" > "$ROOT/etc/kernelstub/configuration"
    stub uname "echo $KERNEL_VERSION"
    stub update-initramfs
    stub lsinitramfs 'echo lib/firmware/edid/virtual-monitor.bin'
    stub kernelstub
}

# Fedora's grubby (grubby-bls) on the arguments of the boot entries, kept in the file grubby-args of
# the case: --info=ALL lists them as args="...", among the other fields of the entry (its title may
# hold a -- word, which goes to no kernel); --update-kernel=ALL --remove-args=WORDS drops the
# first word equal to each one, and --args=WORDS every word with the key of each one (all the video=
# for video=HDMI-A-1:e) before it adds them all at the end, as its update_args does
GRUBBY="$TEMPORARY/grubby"
cat > "$GRUBBY" <<'EOF'
#!/bin/bash
file="$(dirname "$ROOT")/grubby-args"
[[ "$1" != --info=ALL ]] || { printf '%s\n' 'index=0' 'kernel="/boot/vmlinuz-6.1.0-test"' "args=\"$(cat "$file")\"" 'title="Fedora Linux (6.1.0-test) -- test"'; exit 0; }
option="${2%%=*}"
given="${2#*=}"
words=($(cat "$file"))
for change in $given; do
    kept=()
    removed=""
    for word in "${words[@]}"; do
        [[ "$option" != --remove-args || -n "$removed" || "$word" != "$change" ]] || { removed=yes; continue; }
        [[ "$option" != --args || ( "$word" != "${change%%=*}" && "$word" != "${change%%=*}="* ) ]] || continue
        kept+=("$word")
    done

    words=("${kept[@]}")
done

[[ "$option" != --args ]] || words+=($given)
echo "${words[*]}" > "$file"
EOF
chmod +x "$GRUBBY"

# The words of earlier runs, and the same words in the order they are removed in. Five of them, since
# each awk lists an array in an order of its own: mawk (Debian) has fewer already sorted, and a run
# with them would pass without the sort
OLD_WORDS="video=HDMI-A-1:e video=HDMI-A-1:D video=HDMI-A-1:1920x1080@60e drm.edid_firmware=HDMI-A-1:edid/old.bin drm.edid_firmware=HDMI-A-1:edid/new.bin"
SORTED_OLD_WORDS="drm.edid_firmware=HDMI-A-1:edid/new.bin drm.edid_firmware=HDMI-A-1:edid/old.bin video=HDMI-A-1:1920x1080@60e video=HDMI-A-1:D video=HDMI-A-1:e"

# The arguments of the boot entries after grubby (see GRUBBY)
grubby_arguments() {
    cat "$CASE/grubby-args"
}

# Fedora: GRUB_CMDLINE_LINUX only, dracut, and grubby for the boot entries, whose arguments are ARGS
fedora() {
    new_case
    mkdir -p "$ROOT/etc/default"
    printf 'GRUB_TIMEOUT=5\nGRUB_CMDLINE_LINUX="rhgb quiet"\n' > "$ROOT/etc/default/grub"
    stub uname "echo $KERNEL_VERSION"
    stub dracut
    stub lsinitrd 'echo lib/firmware/edid/virtual-monitor.bin'
    printf '%s\n' "$1" > "$CASE/grubby-args"
    stub grubby "\"$GRUBBY\" \"\$@\""
}

# Arch: mkinitcpio, its images named after the preset
arch() {
    new_case
    mkdir -p "$ROOT/boot"
    : > "$ROOT/boot/initramfs-linux.img"
    : > "$ROOT/boot/initramfs-linux-fallback.img"
    stub uname "echo $KERNEL_VERSION"
    stub mkinitcpio
    stub lsinitcpio '[[ "$1" == *-fallback.img ]] && exit 0; echo lib/firmware/edid/virtual-monitor.bin'
}

# Raspberry Pi OS: one line in cmdline.txt (FILE TEXT) and initramfs-tools
raspberry() {
    new_case
    mkdir -p "$(dirname "$ROOT/$1")"
    printf '%s\n' "$2" > "$ROOT/$1"
    stub uname "echo $KERNEL_VERSION"
    stub update-initramfs
    stub lsinitramfs 'echo lib/firmware/edid/virtual-monitor.bin'
}

# A machine with no boot image tool; the boot setup comes after
no_boot_image() {
    new_case
    stub uname "echo $KERNEL_VERSION"
}

# GRUB whose command line is the line $1, as it stands
grub_with_line() {
    grub ""
    printf 'GRUB_TIMEOUT=5\n%s\n' "$1" > "$ROOT/etc/default/grub"
}

# The LoaderInfo EFI variable that the boot loader $1 leaves: attributes, then its name in UTF-16
loader_information() {
    local name="$1" position
    mkdir -p "$ROOT/sys/firmware/efi/efivars"
    {
        printf '\006\000\000\000'
        for ((position = 0; position < ${#name}; position++)); do
            printf '%s\000' "${name:position:1}"
        done

        printf '\000\000'
    } > "$ROOT/sys/firmware/efi/efivars/LoaderInfo-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f"
}

# A systemd-boot entry with the options $1
loader_entry() {
    mkdir -p "$ROOT/boot/loader/entries"
    printf 'title Linux\nlinux /vmlinuz\noptions %s\n' "$1" > "$ROOT/boot/loader/entries/linux.conf"
}

# u-boot-update as u-boot-menu 4 (Debian 13) does it: U_BOOT_PARAMETERS from /etc/default/u-boot and
# the conf.d fragments, else /etc/kernel/cmdline without root=, else "ro quiet", into extlinux.conf
UBOOT_UPDATE='U_BOOT_PARAMETERS=""
for file in "$ROOT/etc/default/u-boot" "$ROOT"/usr/share/u-boot-menu/conf.d/*.conf "$ROOT"/etc/u-boot-menu/conf.d/*.conf; do
    [ -f "$file" ] && . "$file"
done

[ -n "$U_BOOT_PARAMETERS" ] || [ ! -f "$ROOT/etc/kernel/cmdline" ] || U_BOOT_PARAMETERS="$(sed -e "s/root=[^[:space:]]*//" -e "s/^[[:space:]]*//" "$ROOT/etc/kernel/cmdline")"
mkdir -p "$ROOT/boot/extlinux"
printf "label linux\n  append root=/dev/mmcblk0p2 %s\n" "${U_BOOT_PARAMETERS:-ro quiet}" > "$ROOT/boot/extlinux/extlinux.conf"'

line() {
    grep "$1" "$2"
}

# cp fails, as on a full disk, for the copy that replaces the file $1 (see replace_file)
failing_copy() {
    stub cp "[[ \"\$*\" == *'$1.virtual-monitor-new'* ]] && { echo 'cp: write error: No space left on device' >&2; exit 1; }; exec '$(command -v cp)' \"\$@\""
}

echo "# permissions and input"
new_case
FAKE_UID=1000 run_script "$SCRIPT" "$EDID"
status_is 1 "fails without root"
contains "$ERRORS" "Run with sudo." "asks for sudo"
check "copies nothing without root" test ! -e "$ROOT/lib"

new_case
run_script "$SCRIPT" "$CASE/missing.bin"
status_is 1 "missing EDID fails"
contains "$ERRORS" "missing.bin not found" "says which file is missing"

new_case
printf 'short' > "$CASE/short.bin"
run_script "$SCRIPT" "$CASE/short.bin"
status_is 1 "a file that is not 256 bytes fails"
contains "$ERRORS" "is not 256 bytes" "explains the size"
check "does not copy an invalid file" test ! -e "$ROOT/lib/firmware/edid/virtual-monitor.bin"

echo "# Armbian"
armbian "extraargs=cma=256M"
# What set-edid.sh left, and a file of someone else in the same folder
mkdir -p "$ROOT/var/lib/virtual-monitor" "$ROOT/etc/systemd/system" "$ROOT/usr/local/lib/virtual-monitor"
cp "$EDID" "$ROOT/var/lib/virtual-monitor/edid.bin"
echo HDMI-A-1 > "$ROOT/var/lib/virtual-monitor/output"
: > "$ROOT/var/lib/virtual-monitor/other"
: > "$ROOT/etc/systemd/system/virtual-monitor-edid.service"
: > "$ROOT/usr/local/lib/virtual-monitor/set-edid.sh"
stub systemctl
run_script "$SCRIPT" "$EDID"
status_is 0 "installs on Armbian"
for file in var/lib/virtual-monitor/edid.bin var/lib/virtual-monitor/output etc/systemd/system/virtual-monitor-edid.service usr/local/lib/virtual-monitor/set-edid.sh; do
    check "undoes set-edid.sh: removes $file" test ! -e "$ROOT/$file"
done

called "systemctl disable --quiet virtual-monitor-edid.service"
check "leaves the other files of the folder" test -e "$ROOT/var/lib/virtual-monitor/other"
contains "$OUTPUT" "The kept EDID is gone; the installed one comes back at the next boot." "says the EDID set without reboot is gone"
check "copies the EDID where the kernel looks for it" cmp "$EDID" "$ROOT/lib/firmware/edid/virtual-monitor.bin"
check "initramfs hook is executable" test -x "$ROOT/etc/initramfs-tools/hooks/edid-virtual-monitor"
contains "$ROOT/etc/initramfs-tools/hooks/edid-virtual-monitor" 'cp /lib/firmware/edid/virtual-monitor.bin "${DESTDIR}/lib/firmware/edid/"' "hook copies the EDID into the image"
check "the hook is exactly the expected script" test "$(cat "$ROOT/etc/initramfs-tools/hooks/edid-virtual-monitor")" = "$(printf '%s\n' '#!/bin/sh' 'PREREQ=""' 'prereqs() { echo "$PREREQ"; }' 'case "$1" in prereqs) prereqs; exit 0 ;; esac' 'mkdir -p "${DESTDIR}/lib/firmware/edid"' 'cp /lib/firmware/edid/virtual-monitor.bin "${DESTDIR}/lib/firmware/edid/"')"
check "without dracut, creates no dracut configuration" test ! -e "$ROOT/etc/dracut.conf.d"
called "update-initramfs -u -k $KERNEL_VERSION"
called "lsinitramfs $ROOT/boot/initrd.img-$KERNEL_VERSION"
check "appends the parameters to extraargs" test "$(line '^extraargs=' "$ROOT/boot/armbianEnv.txt")" = "extraargs=cma=256M $PARAMETERS"
check "keeps the other lines" grep -qx 'rootdev=UUID=abc' "$ROOT/boot/armbianEnv.txt"
check "keeps the original" test "$(line '^extraargs=' "$ROOT/boot/armbianEnv.txt.before-edid")" = "extraargs=cma=256M"
contains "$OUTPUT" "ok (lsinitramfs)" "checks the image with lsinitramfs"
contains "$OUTPUT" "Done" "ends with the reboot instruction"
not_called update-grub

run_script "$SCRIPT" "$EDID"
status_is 0 "reinstalls on Armbian"
check "does not duplicate the parameters" test "$(line '^extraargs=' "$ROOT/boot/armbianEnv.txt")" = "extraargs=cma=256M $PARAMETERS"
check "does not overwrite the saved original" test "$(line '^extraargs=' "$ROOT/boot/armbianEnv.txt.before-edid")" = "extraargs=cma=256M"

armbian "extraargs=video=HDMI-A-1:D drm.edid_firmware=HDMI-A-1:edid/old.bin"
run_script "$SCRIPT" "$EDID"
check "replaces old parameters leaving no leading space" test "$(line '^extraargs=' "$ROOT/boot/armbianEnv.txt")" = "extraargs=$PARAMETERS"

armbian "# no extraargs"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs without an extraargs line"
check "creates the extraargs line" test "$(line '^extraargs=' "$ROOT/boot/armbianEnv.txt")" = "extraargs=$PARAMETERS"
check "creates the line only once" test "$(grep -c '^extraargs=' "$ROOT/boot/armbianEnv.txt")" = 1

armbian $'#extraargs= video=HDMI-A-1:D drm.edid_firmware=HDMI-A-1:edid/old.bin\nextraargs=cma=256M'
run_script "$SCRIPT" "$EDID"
check "changes the extraargs line, not a commented one" test "$(cat "$ROOT/boot/armbianEnv.txt")" = "$(printf '%s\n' 'verbosity=1' '#extraargs= video=HDMI-A-1:D drm.edid_firmware=HDMI-A-1:edid/old.bin' "extraargs=cma=256M $PARAMETERS" 'rootdev=UUID=abc')"

armbian "#extraargs=cma=256M"
run_script "$SCRIPT" "$EDID"
check "a commented extraargs line is not the setting" test "$(cat "$ROOT/boot/armbianEnv.txt")" = "$(printf '%s\n' 'verbosity=1' '#extraargs=cma=256M' 'rootdev=UUID=abc' "extraargs=$PARAMETERS")"

armbian $'overlay_extraargs=keep\nextraargs=cma=256M'
run_script "$SCRIPT" "$EDID"
check "leaves a key that only ends in extraargs= alone" test "$(cat "$ROOT/boot/armbianEnv.txt")" = "$(printf '%s\n' 'verbosity=1' 'overlay_extraargs=keep' "extraargs=cma=256M $PARAMETERS" 'rootdev=UUID=abc')"

armbian "extraargs=cma=256M -- splash"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a -- in extraargs"
check "puts the parameters before the -- of extraargs" test "$(line '^extraargs=' "$ROOT/boot/armbianEnv.txt")" = "extraargs=cma=256M $PARAMETERS -- splash"

echo "# GRUB"
grub "quiet splash"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with GRUB and dracut"
check "adds the EDID to dracut, and nothing else" test "$(cat "$ROOT/etc/dracut.conf.d/90-edid-virtual-monitor.conf")" = 'install_items+=" /lib/firmware/edid/virtual-monitor.bin "'
check "without update-initramfs, creates no hook" test ! -e "$ROOT/etc/initramfs-tools"
called "dracut -f --kver $KERNEL_VERSION"
called "lsinitrd --kver $KERNEL_VERSION"
called "update-grub"
contains "$OUTPUT" "ok (lsinitrd)" "checks the image with lsinitrd"
check "appends the parameters to GRUB" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash $PARAMETERS\""
check "keeps the original GRUB" grep -qx 'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"' "$ROOT/etc/default/grub.before-edid"
check "keeps the other GRUB lines" grep -qx 'GRUB_TIMEOUT=5' "$ROOT/etc/default/grub"

run_script "$SCRIPT" "$EDID"
check "does not duplicate the parameters in GRUB" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash $PARAMETERS\""
check "does not overwrite the saved GRUB" grep -qx 'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"' "$ROOT/etc/default/grub.before-edid"

grub ""
run_script "$SCRIPT" "$EDID"
check "empty GRUB has no leading space" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"$PARAMETERS\""

grub "quiet video=HDMI-A-1:D drm.edid_firmware=HDMI-A-1:edid/old.bin splash"
run_script "$SCRIPT" "$EDID"
check "replaces old parameters in GRUB" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash $PARAMETERS\""

grub "quiet my.drm.edid_firmware=keep"
run_script "$SCRIPT" "$EDID"
check "keeps a parameter that only ends with the EDID option" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet my.drm.edid_firmware=keep $PARAMETERS\""

grub "quiet"
: > "$ROOT/etc/default/grub.d"
run_script "$SCRIPT" "$EDID"
status_is 0 "a file named grub.d is no drop-in folder"
check "with a file named grub.d, sets /etc/default/grub" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet $PARAMETERS\""

echo "# GRUB values"
grub_with_line 'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash" '
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with blanks after the GRUB value"
check "adds inside the quotes and keeps the blanks after them" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash $PARAMETERS\" "

grub_with_line 'GRUB_CMDLINE_LINUX_DEFAULT="quiet" # set by the installer'
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a comment after the GRUB value"
check "adds inside the quotes, not in the comment" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet $PARAMETERS\" # set by the installer"

grub_with_line "GRUB_CMDLINE_LINUX_DEFAULT='quiet drm.edid_firmware=HDMI-A-1:edid/old.bin splash'"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a GRUB value in single quotes"
check "rewrites inside the single quotes" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT='quiet splash $PARAMETERS'"

grub_with_line 'GRUB_CMDLINE_LINUX_DEFAULT=quiet # one word'
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a GRUB value in no quotes"
check "puts the value in double quotes and keeps the comment" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet $PARAMETERS\" # one word"

grub_with_line 'GRUB_CMDLINE_LINUX_DEFAULT='
run_script "$SCRIPT" "$EDID"
check "fills a GRUB value with nothing after the equal sign" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"$PARAMETERS\""

grub_with_line $'GRUB_CMDLINE_LINUX_DEFAULT="quiet\nsplash"'
cp "$ROOT/etc/default/grub" "$CASE/grub"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a GRUB value over two lines"
contains "$ERRORS" "Could not add the kernel parameters to GRUB_CMDLINE_LINUX_DEFAULT in $ROOT/etc/default/grub" "says which value it cannot read"
contains "$ERRORS" "Add them by hand: $PARAMETERS" "gives the parameters to add by hand"
check "leaves GRUB as it was" cmp "$CASE/grub" "$ROOT/etc/default/grub"
not_called update-grub

# A value it cannot rewrite may hold our drm.edid_firmware= without our video=: it holds the
# parameters neither before a -- nor after one, and no later word takes their place
grub_with_line "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet \\\"x\\\" $FIRMWARE\""
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a GRUB value it cannot rewrite that holds only our drm.edid_firmware="
contains "$ERRORS" "Could not add the kernel parameters to GRUB_CMDLINE_LINUX_DEFAULT in $ROOT/etc/default/grub" "says it cannot read the value that holds only our drm.edid_firmware="
not_contains "$ERRORS" "would come after ours" "does not blame a later word for the missing video="

grub_with_line '  GRUB_CMDLINE_LINUX_DEFAULT="quiet nvidia-drm.modeset=1"'
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with an indented GRUB value"
check "rewrites the indented line and adds no other" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' "  GRUB_CMDLINE_LINUX_DEFAULT=\"quiet nvidia-drm.modeset=1 $PARAMETERS\"")"

grub_with_line 'export GRUB_CMDLINE_LINUX_DEFAULT="quiet nvidia-drm.modeset=1"'
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with an exported GRUB value"
check "rewrites the exported line and adds no other" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' "export GRUB_CMDLINE_LINUX_DEFAULT=\"quiet nvidia-drm.modeset=1 $PARAMETERS\"")"

# Each value the check would run as root differently once rewritten stays as it is; splash, as a
# command, records whether the check ran it
for value in 'quiet\ splash' 'a"b ;splash;"' '"quiet \" ; splash ; \""' '"quiet $(echo splash)"' '"quiet ${SPLASH:-splash}"'; do
    grub_with_line "GRUB_CMDLINE_LINUX_DEFAULT=$value"
    stub splash
    cp "$ROOT/etc/default/grub" "$CASE/grub"
    run_script "$SCRIPT" "$EDID"
    status_is 1 "stops on the GRUB value $value"
    contains "$ERRORS" "Add them by hand: $PARAMETERS" "gives the parameters to add by hand for $value"
    check "leaves GRUB as it was with $value" cmp "$CASE/grub" "$ROOT/etc/default/grub"
    not_called splash
done

# The parameters to add by hand hold the entries of others that the script merges into ours: those
# sh gives GRUB_CMDLINE_LINUX, then those of the GRUB_CMDLINE_LINUX_DEFAULT value it cannot rewrite
grub_with_line 'GRUB_CMDLINE_LINUX="rhgb drm.edid_firmware=DP-2:edid/a.bin"'
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet drm.edid_firmware=DP-3:edid/c.bin $(echo splash)"' >> "$ROOT/etc/default/grub"
cp "$ROOT/etc/default/grub" "$CASE/grub"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a GRUB value with a command, next to user's entries"
contains "$ERRORS" "Add them by hand: $FIRMWARE,DP-2:edid/a.bin,DP-3:edid/c.bin $VIDEO" "the parameters to add by hand keep the user's entries of GRUB_CMDLINE_LINUX and of the value it cannot rewrite"
check "leaves GRUB as it was with a command and user's entries" cmp "$CASE/grub" "$ROOT/etc/default/grub"

# A GRUB_CMDLINE_LINUX_DEFAULT line that a later one sets again gives the kernel nothing: its entry
# is not in the parameters to add by hand
grub_with_line 'GRUB_CMDLINE_LINUX="rhgb drm.edid_firmware=DP-2:edid/a.bin"'
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet drm.edid_firmware=DP-3:edid/c.bin"' 'GRUB_CMDLINE_LINUX_DEFAULT="$(echo quiet)"' >> "$ROOT/etc/default/grub"
cp "$ROOT/etc/default/grub" "$CASE/grub"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a GRUB value with a command after a line it sets again"
contains "$ERRORS" "Add them by hand: $FIRMWARE,DP-2:edid/a.bin $VIDEO" "the parameters to add by hand leave out the entry of the line set again"
check "leaves GRUB as it was with a command after a line it sets again" cmp "$CASE/grub" "$ROOT/etc/default/grub"

# The entry of a line that a later one sets again stays out of ours: the user switched it off. The
# entry of a line that the last one adds to goes into ours
grub_with_line 'GRUB_CMDLINE_LINUX_DEFAULT="quiet drm.edid_firmware=DP-2:edid/old.bin"'
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in GRUB after a line that a later one sets again"
check "the last line gets the parameters without the entry of the line set again" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet $PARAMETERS\"")"

grub_with_line 'GRUB_CMDLINE_LINUX_DEFAULT="quiet drm.edid_firmware=DP-2:edid/a.bin"'
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT splash"' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in GRUB after a line that the last one adds to"
check "the last line gets the parameters with the entry of the line it adds to" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT splash $FIRMWARE,DP-2:edid/a.bin $VIDEO\"")"

grub "quiet"
chmod 600 "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a GRUB only root reads"
check "keeps the permissions of GRUB" test "$(ls -l "$ROOT/etc/default/grub" | cut -c1-10)" = "-rw-------"
check "leaves no copy of the new GRUB behind" test ! -e "$ROOT/etc/default/grub.virtual-monitor-new"

grub "quiet drm.edid_firmware=DP-2:edid/kvm-1080p.bin video=DP-2:e"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in GRUB next to a user's own drm.edid_firmware="
check "puts the user's entry in our drm.edid_firmware=, the only one the kernel keeps" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet video=DP-2:e $FIRMWARE,DP-2:edid/kvm-1080p.bin $VIDEO\""

run_script "$SCRIPT" "$EDID"
check "keeps the user's entry when it runs again" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet video=DP-2:e $FIRMWARE,DP-2:edid/kvm-1080p.bin $VIDEO\""

echo "# GRUB drop-in (Debian, Ubuntu)"
grub_drop_in "quiet drm.edid_firmware=HDMI-A-1:edid/old.bin"
printf '#GRUB_CMDLINE_LINUX_DEFAULT="quiet drm.edid_firmware=HDMI-A-1:edid/example.bin"\n' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
check "removes the old parameters from GRUB, not from a comment" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' '#GRUB_CMDLINE_LINUX_DEFAULT="quiet drm.edid_firmware=HDMI-A-1:edid/example.bin"')"

grub_drop_in "quiet splash"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d folder"
called "update-grub"
contains "$OUTPUT" "Adjusting the kernel parameters in $DROP_IN" "says it writes the drop-in"
check "the drop-in is exactly a comment and the line that adds the parameters" test "$(cat "$DROP_IN")" = "$(printf '%s\n' '# Virtual monitor EDID, written by install-edid.sh. To undo: delete this file and run update-grub (a drm.edid_firmware= of your own in GRUB_CMDLINE_LINUX_DEFAULT of /etc/default/grub moved here: put it back there).' "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $PARAMETERS\"")"
check "adds to what the other grub.d files set" test "$(grub_command_line)" = "console=tty1 $PARAMETERS"
check "leaves /etc/default/grub as it was" grep -qx 'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"' "$ROOT/etc/default/grub"
check "keeps no backup of an unchanged GRUB" test ! -e "$ROOT/etc/default/grub.before-edid"

run_script "$SCRIPT" "$EDID"
check "does not duplicate the drop-in line" test "$(grep -c '^GRUB_CMDLINE_LINUX_DEFAULT=' "$DROP_IN")" = 1
check "does not duplicate the parameters" test "$(grub_command_line)" = "console=tty1 $PARAMETERS"

grub_drop_in "quiet $PARAMETERS splash"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs over an earlier version"
check "removes the parameters an earlier version wrote in GRUB" grep -qx 'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"' "$ROOT/etc/default/grub"
check "keeps the GRUB of the earlier version" grep -qx "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet $PARAMETERS splash\"" "$ROOT/etc/default/grub.before-edid"

grub_drop_in "$PARAMETERS"
run_script "$SCRIPT" "$EDID"
check "leaves an empty GRUB line empty" grep -qx 'GRUB_CMDLINE_LINUX_DEFAULT=""' "$ROOT/etc/default/grub"

grub_drop_in "quiet"
printf 'export GRUB_CMDLINE_LINUX_DEFAULT="splash drm.edid_firmware=HDMI-A-1:edid/old.bin"\n' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
check "removes the parameters an earlier version wrote on an exported line" grep -qx 'export GRUB_CMDLINE_LINUX_DEFAULT="splash"' "$ROOT/etc/default/grub"

grub_drop_in "quiet"
printf '#GRUB_CMDLINE_LINUX_DEFAULT="quiet drm.edid_firmware=HDMI-A-1:edid/example.bin"\n' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
check "with the parameters only in a comment, keeps no backup of GRUB" test ! -e "$ROOT/etc/default/grub.before-edid"

grub_drop_in "quiet video=DP-2:e drm.edid_firmware=DP-2:edid/kvm-1080p.bin,HDMI-A-1:edid/old.bin"
printf '#GRUB_CMDLINE_LINUX_DEFAULT="drm.edid_firmware=DP-3:edid/commented.bin"\n' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d folder next to a user's own drm.edid_firmware="
check "moves the user's entry into the drop-in, whose drm.edid_firmware= comes last" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$DROP_IN")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $FIRMWARE,DP-2:edid/kvm-1080p.bin $VIDEO\""
check "takes the drm.edid_firmware= out of /etc/default/grub, a comment aside" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet video=DP-2:e"' '#GRUB_CMDLINE_LINUX_DEFAULT="drm.edid_firmware=DP-3:edid/commented.bin"')"
check "update-grub sees the user's entry and ours" test "$(grub_command_line)" = "console=tty1 $FIRMWARE,DP-2:edid/kvm-1080p.bin $VIDEO"

run_script "$SCRIPT" "$EDID"
check "keeps the user's entry, now in the drop-in, when it runs again" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$DROP_IN")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $FIRMWARE,DP-2:edid/kvm-1080p.bin $VIDEO\""

grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX_DEFAULT=drm.edid_firmware=DP-2:edid/kvm-1080p.bin # drm.edid_firmware=DP-3:edid/old.bin\n' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d folder and a value in no quotes that starts with drm.edid_firmware="
check "moves the user's entry of a value in no quotes into the drop-in, not the one of the comment after it" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$DROP_IN")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $FIRMWARE,DP-2:edid/kvm-1080p.bin $VIDEO\""

# GRUB puts GRUB_CMDLINE_LINUX first on the kernel command line, and the kernel keeps only the last
# drm.edid_firmware=: the user's entries there, and in the other grub.d files, go into ours
grub_drop_in "quiet drm.edid_firmware=DP-2:edid/mine.bin"
printf 'GRUB_CMDLINE_LINUX="rootflags=x drm.edid_firmware=DP-2:edid/mine.bin,HDMI-A-1:edid/old.bin,DP-4:edid/d.bin video=HDMI-A-1:D"\n' >> "$ROOT/etc/default/grub"
printf 'GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX drm.edid_firmware=DP-3:edid/cloud.bin"\n' >> "$ROOT/etc/default/grub.d/50-cloudimg-settings.cfg"
cp "$ROOT/etc/default/grub.d/50-cloudimg-settings.cfg" "$CASE/cloud.cfg"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d folder and a drm.edid_firmware= of the user's in GRUB_CMDLINE_LINUX"
check "the drop-in gets the user's entries of GRUB_CMDLINE_LINUX and of the other grub.d files, each once, after ours" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$DROP_IN")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $FIRMWARE,DP-2:edid/mine.bin,DP-4:edid/d.bin,DP-3:edid/cloud.bin $VIDEO\""
check "takes our entry and video= of this output out of GRUB_CMDLINE_LINUX, and keeps the user's entries there for the recovery entries" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' 'GRUB_CMDLINE_LINUX="rootflags=x drm.edid_firmware=DP-2:edid/mine.bin,DP-4:edid/d.bin"')"
check "keeps the GRUB_CMDLINE_LINUX it changed" grep -qx 'GRUB_CMDLINE_LINUX="rootflags=x drm.edid_firmware=DP-2:edid/mine.bin,HDMI-A-1:edid/old.bin,DP-4:edid/d.bin video=HDMI-A-1:D"' "$ROOT/etc/default/grub.before-edid"
check "leaves the other grub.d files alone" cmp "$CASE/cloud.cfg" "$ROOT/etc/default/grub.d/50-cloudimg-settings.cfg"
check "ours is the last drm.edid_firmware= the kernel gets" test "$(grub_kernel_line)" = "rootflags=x drm.edid_firmware=DP-2:edid/mine.bin,DP-4:edid/d.bin drm.edid_firmware=DP-3:edid/cloud.bin console=tty1 $FIRMWARE,DP-2:edid/mine.bin,DP-4:edid/d.bin,DP-3:edid/cloud.bin $VIDEO"

run_script "$SCRIPT" "$EDID"
check "running again keeps the entries of the drop-in in their order" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$DROP_IN")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $FIRMWARE,DP-2:edid/mine.bin,DP-4:edid/d.bin,DP-3:edid/cloud.bin $VIDEO\""

grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX="drm.edid_firmware=DP-2:edid/b.bin,HDMI-A-10:edid/mine.bin"\n' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d folder next to a user's entry for HDMI-A-10"
check "the drop-in puts the entry for HDMI-A-10 before ours" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$DROP_IN")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT drm.edid_firmware=HDMI-A-10:edid/mine.bin,HDMI-A-1:edid/virtual-monitor.bin,DP-2:edid/b.bin $VIDEO\""

grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX="rootflags=x"\n' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
check "with no drm.edid_firmware= in GRUB_CMDLINE_LINUX, keeps no backup of GRUB" test ! -e "$ROOT/etc/default/grub.before-edid"

# A value that loses no word stays as it is: no quotes added, no blanks joined
grub_drop_in ""
printf '%s\n' 'GRUB_TIMEOUT=5' 'GRUB_CMDLINE_LINUX_DEFAULT=quiet' 'GRUB_CMDLINE_LINUX=" rootflags=x  splash"' > "$ROOT/etc/default/grub"
cp "$ROOT/etc/default/grub" "$CASE/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d folder, a GRUB value in no quotes and blanks to join"
check "leaves /etc/default/grub with a value in no quotes and double blanks as it was" cmp "$CASE/grub" "$ROOT/etc/default/grub"
check "with a value in no quotes and double blanks, keeps no backup of GRUB" test ! -e "$ROOT/etc/default/grub.before-edid"

# A value of one word changes when that word does
grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX="drm.edid_firmware=DP-2:edid/a.bin,HDMI-A-1:edid/old.bin"\n' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d folder and our entry in a GRUB_CMDLINE_LINUX of one word"
check "takes our entry out of the one word of GRUB_CMDLINE_LINUX" grep -qx 'GRUB_CMDLINE_LINUX="drm.edid_firmware=DP-2:edid/a.bin"' "$ROOT/etc/default/grub"
check "with our entry in the one word of GRUB_CMDLINE_LINUX, keeps a backup of GRUB" test -e "$ROOT/etc/default/grub.before-edid"

grub_drop_in ""
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet drm.edid_firmware=HDMI-A-1:edid/old.bin"' 'GRUB_CMDLINE_LINUX="rhgb drm.edid_firmware=DP-2:edid/a.bin,HDMI-A-1:edid/old.bin"' > "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d folder and our entry in the last word of the GRUB values"
check "takes our entry out of the last word of GRUB_CMDLINE_LINUX" grep -qx 'GRUB_CMDLINE_LINUX="rhgb drm.edid_firmware=DP-2:edid/a.bin"' "$ROOT/etc/default/grub"
check "takes our last word out of GRUB_CMDLINE_LINUX_DEFAULT" grep -qx 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' "$ROOT/etc/default/grub"

# What follows the value, such as a comment, is no value
grub_drop_in ""
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash" # was: drm.edid_firmware=DP-2:edid/old-tv.bin' "GRUB_CMDLINE_LINUX='rootflags=x drm.edid_firmware=DP-4:edid/mine.bin' # drm.edid_firmware=DP-3:edid/old.bin" > "$ROOT/etc/default/grub"
cp "$ROOT/etc/default/grub" "$CASE/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d folder and comments after the GRUB values"
check "the drop-in takes the user's entry of a value in single quotes, not the entries of the comments" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$DROP_IN")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $FIRMWARE,DP-4:edid/mine.bin $VIDEO\""
check "leaves /etc/default/grub as it was, with its comments" cmp "$CASE/grub" "$ROOT/etc/default/grub"
check "with drm.edid_firmware= only in comments and entries of others, keeps no backup of GRUB" test ! -e "$ROOT/etc/default/grub.before-edid"

# A value the script cannot rewrite keeps its drm.edid_firmware=, before ours on the kernel command
# line: the entries come from what sh reads
grub_drop_in ""
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet acpi_osi=\"Windows 2015\" drm.edid_firmware=DP-2:edid/a.bin"' > "$ROOT/etc/default/grub"
cp "$ROOT/etc/default/grub" "$CASE/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d folder and a GRUB value with escaped quotes"
check "the drop-in takes the user's entry of the value with escaped quotes" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$DROP_IN")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $FIRMWARE,DP-2:edid/a.bin $VIDEO\""
check "leaves the value with escaped quotes as it is" cmp "$CASE/grub" "$ROOT/etc/default/grub"
check "the last drm.edid_firmware= update-grub passes holds the user's entry" test "$(grub_kernel_line)" = " console=tty1 $FIRMWARE,DP-2:edid/a.bin $VIDEO"

grub_drop_in ""
rm "$ROOT/etc/default/grub.d/50-cloudimg-settings.cfg"
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet' '  drm.edid_firmware=DP-2:edid/a.bin"' 'GRUB_CMDLINE_LINUX="rootflags=x"' > "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d folder and a GRUB value over two lines"
check "the drop-in takes the user's entry of the value over two lines" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$DROP_IN")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $FIRMWARE,DP-2:edid/a.bin $VIDEO\""

grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX="rhgb drm.edid_firmware=DP-3:edid/virtual-monitor.bin video=DP-3:e video=HDMI-A-1:D"\n' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d folder and only our words in GRUB_CMDLINE_LINUX"
check "our drm.edid_firmware= of an earlier run on another output, its video= and video= of this output leave GRUB_CMDLINE_LINUX" grep -qx 'GRUB_CMDLINE_LINUX="rhgb"' "$ROOT/etc/default/grub"

# Nothing is written when the check stops: the files change first in a copy (in TMPDIR, which the
# script empties again)
nothing_written() {
    check "$1: writes no drop-in" test ! -e "$DROP_IN"
    check "$1: leaves /etc/default/grub as it was" cmp "$CASE/grub" "$ROOT/etc/default/grub"
    check "$1: keeps no copy of the unchanged /etc/default/grub" test ! -e "$ROOT/etc/default/grub.before-edid"
    check "$1: leaves no copy of the GRUB files in TMPDIR" test -z "$(ls -A "$CASE/tmp")"
    not_called update-grub
    not_contains "$OUTPUT" "Done" "$1: does not say Done"
}

# update-grub reads the grub.d files in order: one after ours can set the value again
grub_drop_in "quiet drm.edid_firmware=DP-2:edid/a.bin"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="console=ttyS0"\n' > "$ROOT/etc/default/grub.d/99-zz-serial.cfg"
printf 'GRUB_TIMEOUT=1\n' > "$ROOT/etc/default/grub.d/99-zz-timeout.cfg"
cp "$ROOT/etc/default/grub" "$CASE/grub"
mkdir "$CASE/tmp"
TMPDIR="$CASE/tmp" run_script "$SCRIPT" "$EDID"
status_is 1 "stops when a grub.d file after ours sets GRUB_CMDLINE_LINUX_DEFAULT again"
contains "$ERRORS" "update-grub would not pass the kernel parameters: a file of $ROOT/etc/default/grub.d read after $DROP_IN sets GRUB_CMDLINE_LINUX_DEFAULT again, or adds a drm.edid_firmware= or a video=HDMI-A-1: after ours:" "says update-grub would lose the parameters"
contains "$ERRORS" "    $ROOT/etc/default/grub.d/99-zz-serial.cfg" "names the file that sets the value again"
not_contains "$ERRORS" "50-cloudimg-settings.cfg" "does not name a file read before ours"
not_contains "$ERRORS" "99-zz-timeout.cfg" "does not name a file after ours that leaves the value alone"
contains "$ERRORS" "Add them by hand there, then run update-grub: $FIRMWARE,DP-2:edid/a.bin $VIDEO" "gives the parameters to add by hand, with the user's entry"
nothing_written "a grub.d file after ours sets the value again"

# update-grub reads grub.d in byte order whatever the locale: 99-Z.cfg before ours, 99.local.cfg
# and 99_custom.cfg after it, also where the locale sorts 99_custom.cfg first
grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT splash"\n' > "$ROOT/etc/default/grub.d/99-Z.cfg"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT nomodeset"\n' > "$ROOT/etc/default/grub.d/99.local.cfg"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="console=ttyS0"\n' > "$ROOT/etc/default/grub.d/99_custom.cfg"
cp "$ROOT/etc/default/grub" "$CASE/grub"
mkdir "$CASE/tmp"
LC_ALL="$COLLATING_LOCALE" TMPDIR="$CASE/tmp" run_script "$SCRIPT" "$EDID"
status_is 1 "stops on 99_custom.cfg, which update-grub reads after ours in byte order"
contains "$ERRORS" "    $ROOT/etc/default/grub.d/99_custom.cfg" "names 99_custom.cfg, read after ours"
not_contains "$ERRORS" "99-Z.cfg" "does not name 99-Z.cfg, read before ours"
not_contains "$ERRORS" "99.local.cfg" "does not name 99.local.cfg, which adds to the value"
nothing_written "99_custom.cfg after ours in byte order"

grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="console=ttyS1"\n' > "$ROOT/etc/default/grub.d/99-Z.cfg"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT nomodeset"\n' > "$ROOT/etc/default/grub.d/99.local.cfg"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT splash"\n' > "$ROOT/etc/default/grub.d/99_custom.cfg"
LC_ALL="$COLLATING_LOCALE" run_script "$SCRIPT" "$EDID"
status_is 0 "installs when 99-Z.cfg, read before ours in byte order, sets the value again"
check "update-grub gets the value of 99-Z.cfg, the parameters, then what 99.local.cfg and 99_custom.cfg add" test "$(LC_ALL="$COLLATING_LOCALE"; grub_command_line)" = "console=ttyS1 $PARAMETERS nomodeset splash"

# The tools run with LC_COLLATE=C; an LC_ALL, which would hide it, gives its value to the other
# categories instead
grub_drop_in "quiet"
stub update-grub 'for name in LC_ALL LC_COLLATE LC_CTYPE LC_NUMERIC LC_TIME LC_MONETARY LC_MESSAGES LC_PAPER LC_NAME LC_ADDRESS LC_TELEPHONE LC_MEASUREMENT LC_IDENTIFICATION; do echo "update-grub sees $name=${!name-unset}"; done'
LC_ALL=POSIX run_script "$SCRIPT" "$EDID"
status_is 0 "installs with an LC_ALL"
contains "$OUTPUT" "update-grub sees LC_ALL=unset" "the tools get no LC_ALL"
contains "$OUTPUT" "update-grub sees LC_COLLATE=C" "the tools get LC_COLLATE=C"
for name in LC_CTYPE LC_NUMERIC LC_TIME LC_MONETARY LC_MESSAGES LC_PAPER LC_NAME LC_ADDRESS LC_TELEPHONE LC_MEASUREMENT LC_IDENTIFICATION; do
    contains "$OUTPUT" "update-grub sees $name=POSIX" "the tools get the value of LC_ALL in $name"
done

grub_drop_in "quiet"
stub update-grub 'for name in LC_ALL LC_COLLATE LC_MESSAGES; do echo "update-grub sees $name=${!name-unset}"; done'
LC_MESSAGES=POSIX LC_COLLATE=POSIX run_script "$SCRIPT" "$EDID"
status_is 0 "installs with no LC_ALL"
check "the tools get LC_COLLATE=C, no LC_ALL and the other categories as they were" test "$(grep 'update-grub sees' "$OUTPUT")" = "$(printf '%s\n' 'update-grub sees LC_ALL=unset' 'update-grub sees LC_COLLATE=C' 'update-grub sees LC_MESSAGES=POSIX')"

# The kernel keeps only the last drm.edid_firmware=: a file after ours that adds one drops ours
grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT drm.edid_firmware=DP-2:edid/a.bin"\n' > "$ROOT/etc/default/grub.d/zz-mine.cfg"
cp "$ROOT/etc/default/grub" "$CASE/grub"
mkdir "$CASE/tmp"
TMPDIR="$CASE/tmp" run_script "$SCRIPT" "$EDID"
status_is 1 "stops when a grub.d file after ours adds a drm.edid_firmware= after ours"
contains "$ERRORS" "sets GRUB_CMDLINE_LINUX_DEFAULT again, or adds a drm.edid_firmware= or a video=HDMI-A-1: after ours:" "says a file after ours changes the value"
contains "$ERRORS" "    $ROOT/etc/default/grub.d/zz-mine.cfg" "names the file that adds a drm.edid_firmware="
contains "$ERRORS" "Add them by hand there, then run update-grub: $FIRMWARE,DP-2:edid/a.bin $VIDEO" "gives the parameters with the entry of the later file"
not_contains "$ERRORS" "a -- word" "does not blame a -- for the later drm.edid_firmware="
nothing_written "a grub.d file after ours adds a drm.edid_firmware="

# The kernel keeps the last video= of an output: a file after ours that adds one for ours drops ours
grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT video=HDMI-A-1:1024x768"\n' > "$ROOT/etc/default/grub.d/99_zz.cfg"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT video=DP-1:d"\n' > "$ROOT/etc/default/grub.d/99_zy.cfg"
cp "$ROOT/etc/default/grub" "$CASE/grub"
mkdir "$CASE/tmp"
TMPDIR="$CASE/tmp" run_script "$SCRIPT" "$EDID"
status_is 1 "stops when a grub.d file after ours adds a video= of the output after ours"
check "names only the file that adds a video= of the output" test "$(grep '^    ' "$ERRORS")" = "    $ROOT/etc/default/grub.d/99_zz.cfg"
contains "$ERRORS" "Add them by hand there, then run update-grub: $PARAMETERS" "gives the parameters to add by hand for the later video="
not_contains "$ERRORS" "a -- word" "does not blame a -- for the later video="
nothing_written "a grub.d file after ours adds a video= of the output"

# A video= of the output before ours does no harm: the kernel keeps ours, the last one
grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT video=HDMI-A-1:1024x768"\n' > "$ROOT/etc/default/grub.d/60-mine.cfg"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d file before ours that adds a video= of the output"
check "update-grub gets the earlier video= of the output, then ours" test "$(grub_command_line)" = "console=tty1 video=HDMI-A-1:1024x768 $PARAMETERS"
called update-grub

# sh still runs a line that sets the value on a condition; a later file that only adds to the value
# keeps the parameters
grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT nomodeset"\n' > "$ROOT/etc/default/grub.d/99-zy-video.cfg"
printf '[ -n "$GRUB_CMDLINE_LINUX_DEFAULT" ] && GRUB_CMDLINE_LINUX_DEFAULT="console=ttyS0"\n' > "$ROOT/etc/default/grub.d/99-zz-serial.cfg"
cp "$ROOT/etc/default/grub" "$CASE/grub"
mkdir "$CASE/tmp"
TMPDIR="$CASE/tmp" run_script "$SCRIPT" "$EDID"
status_is 1 "stops when a grub.d file after ours sets GRUB_CMDLINE_LINUX_DEFAULT on a condition"
contains "$ERRORS" "    $ROOT/etc/default/grub.d/99-zz-serial.cfg" "names the file that sets the value on a condition"
not_contains "$ERRORS" "99-zy-video.cfg" "does not name a file after ours that keeps the parameters"
nothing_written "a grub.d file after ours sets the value on a condition"

# update-grub reads a file of grub.d through its link, relative ones too
grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="console=ttyS0"\n' > "$ROOT/etc/default/serial.cfg"
ln -s ../serial.cfg "$ROOT/etc/default/grub.d/99-zz-serial.cfg"
cp "$ROOT/etc/default/grub" "$CASE/grub"
mkdir "$CASE/tmp"
TMPDIR="$CASE/tmp" run_script "$SCRIPT" "$EDID"
status_is 1 "stops when a relative link of grub.d after ours sets GRUB_CMDLINE_LINUX_DEFAULT again"
contains "$ERRORS" "    $ROOT/etc/default/grub.d/99-zz-serial.cfg" "names the link that sets the value again"
nothing_written "a relative link of grub.d after ours sets the value again"

grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT nomodeset"\n' > "$ROOT/etc/default/video.cfg"
ln -s ../video.cfg "$ROOT/etc/default/grub.d/99-zz-video.cfg"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs when a relative link of grub.d after ours adds to GRUB_CMDLINE_LINUX_DEFAULT"
check "update-grub gets the parameters and what the linked file adds" test "$(grub_command_line)" = "console=tty1 $PARAMETERS nomodeset"

# grub.d may be a link to a folder: nothing goes into that folder before the check passes
for link in absolute relative; do
    grub_drop_in "quiet"
    mv "$ROOT/etc/default/grub.d" "$ROOT/etc/grub-snippets"
    [[ "$link" == relative ]] || ln -s "$ROOT/etc/grub-snippets" "$ROOT/etc/default/grub.d"
    [[ "$link" == absolute ]] || ln -s ../grub-snippets "$ROOT/etc/default/grub.d"
    printf 'GRUB_CMDLINE_LINUX_DEFAULT="console=ttyS0"\n' > "$ROOT/etc/grub-snippets/99-zz-serial.cfg"
    cp "$ROOT/etc/default/grub" "$CASE/grub"
    mkdir "$CASE/tmp"
    TMPDIR="$CASE/tmp" run_script "$SCRIPT" "$EDID"
    status_is 1 "stops when a file after ours sets the value again, with grub.d an $link link"
    contains "$ERRORS" "    $ROOT/etc/default/grub.d/99-zz-serial.cfg" "names the file that sets the value again, with grub.d an $link link"
    check "writes nothing into the folder of an $link link" test "$(ls -A "$ROOT/etc/grub-snippets" | tr '\n' ' ')" = "50-cloudimg-settings.cfg 99-zz-serial.cfg "
    nothing_written "grub.d an $link link, a file after ours sets the value again"
done

grub_drop_in "quiet"
mv "$ROOT/etc/default/grub.d" "$ROOT/etc/grub-snippets"
ln -s ../grub-snippets "$ROOT/etc/default/grub.d"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with grub.d a relative link"
check "writes the drop-in into the folder of the link" test -f "$ROOT/etc/grub-snippets/99-virtual-monitor.cfg"
check "update-grub gets the parameters through the link" test "$(grub_command_line)" = "console=tty1 $PARAMETERS"
called update-grub

# Ours of an earlier run is replaced, not read too: there it named another output
grub_drop_in "quiet"
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT drm.edid_firmware=DP-3:edid/virtual-monitor.bin video=DP-3:e"' > "$DROP_IN"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs over a drop-in of an earlier run on another output"
check "update-grub gets only the parameters of this output" test "$(grub_command_line)" = "console=tty1 $PARAMETERS"

# Ours adds to the value of the files before it: a -- there hands the parameters to init
grub_drop_in "quiet drm.edid_firmware=DP-2:edid/a.bin"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT console=tty1 -- splash"\n' > "$ROOT/etc/default/grub.d/50-cloudimg-settings.cfg"
cp "$ROOT/etc/default/grub" "$CASE/grub"
mkdir "$CASE/tmp"
TMPDIR="$CASE/tmp" run_script "$SCRIPT" "$EDID"
status_is 1 "stops when the GRUB_CMDLINE_LINUX_DEFAULT that ours adds to has a --"
contains "$ERRORS" "The kernel parameters would come after a -- word in GRUB_CMDLINE_LINUX_DEFAULT, as update-grub reads it from $ROOT/etc/default/grub and the files of $ROOT/etc/default/grub.d: the kernel hands the words after it to init." "names the -- that comes before ours"
contains "$ERRORS" "Add them by hand before the --, then run update-grub: $FIRMWARE,DP-2:edid/a.bin $VIDEO" "gives the parameters to add before the --, with the user's entry"
not_contains "$ERRORS" "sets GRUB_CMDLINE_LINUX_DEFAULT again" "does not blame a file read after ours for the --"
nothing_written "a -- in a grub.d file before ours"

# A -- in /etc/default/grub stays there once the user's entry before it leaves for ours
grub_drop_in "quiet drm.edid_firmware=DP-2:edid/a.bin -- single"
rm "$ROOT/etc/default/grub.d/50-cloudimg-settings.cfg"
cp "$ROOT/etc/default/grub" "$CASE/grub"
mkdir "$CASE/tmp"
TMPDIR="$CASE/tmp" run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a -- in GRUB_CMDLINE_LINUX_DEFAULT of /etc/default/grub, which ours adds to"
contains "$ERRORS" "Add them by hand before the --, then run update-grub: $FIRMWARE,DP-2:edid/a.bin $VIDEO" "gives the parameters with the user's entry of the value with a --"
nothing_written "a -- in /etc/default/grub"

grub_drop_in "quiet drm.edid_firmware=DP-2:edid/a.bin"
mkdir "$CASE/tmp"
TMPDIR="$CASE/tmp" run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a grub.d folder and a user's entry in GRUB_CMDLINE_LINUX_DEFAULT"
check "takes the user's entry out of GRUB_CMDLINE_LINUX_DEFAULT once the check passed" grep -qx 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' "$ROOT/etc/default/grub"
check "the drop-in holds the user's entry" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$DROP_IN")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $FIRMWARE,DP-2:edid/a.bin $VIDEO\""
check "leaves no copy of the GRUB files in TMPDIR after installing" test -z "$(ls -A "$CASE/tmp")"

# Ours is written whole or not at all: a failed write keeps the user's entry that an earlier run
# moved into it, and the one still in /etc/default/grub
grub_drop_in "quiet drm.edid_firmware=DP-3:edid/b.bin"
printf '%s\n' '# an earlier run' "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $FIRMWARE,DP-2:edid/a.bin $VIDEO\"" > "$DROP_IN"
cp "$DROP_IN" "$CASE/drop-in.before"
cp "$ROOT/etc/default/grub" "$CASE/grub.before"
failing_copy "$DROP_IN"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when the drop-in cannot be written"
check "a failed write leaves the drop-in, with the user's entry, as it was" cmp "$CASE/drop-in.before" "$DROP_IN"
check "a failed write leaves the user's entry in /etc/default/grub" cmp "$CASE/grub.before" "$ROOT/etc/default/grub"
not_called update-grub

grub_drop_in "quiet"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT nomodeset"\n' > "$ROOT/etc/default/grub.d/99-zz-video.cfg"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs when a grub.d file after ours adds to GRUB_CMDLINE_LINUX_DEFAULT"
check "update-grub gets the parameters and what the later file adds" test "$(grub_command_line)" = "console=tty1 $PARAMETERS nomodeset"
called update-grub

grub_drop_in "quiet"
rm "$STUBS/update-grub"
stub grub2-mkconfig
run_script "$SCRIPT" "$EDID"
status_is 0 "without update-grub, ignores grub.d"
check "writes no drop-in" test ! -e "$DROP_IN"
check "changes /etc/default/grub" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet $PARAMETERS\""

echo "# kernelstub (Pop!_OS)"
pop ""
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with kernelstub"
called "kernelstub -a $PARAMETERS"
not_called "kernelstub -d"
check "keeps the original kernelstub configuration" cmp "$ROOT/etc/kernelstub/configuration" "$ROOT/etc/kernelstub/configuration.before-edid"
called "update-initramfs -u -k $KERNEL_VERSION"
contains "$OUTPUT" "Adjusting the kernel parameters with kernelstub" "says it uses kernelstub"
not_called update-grub

pop "$(printf ', "%s"' $OLD_WORDS video=DP-2:e)"
echo '{"user": {"kernel_options": ["quiet"]}}' > "$ROOT/etc/kernelstub/configuration.before-edid"
run_script "$SCRIPT" "$EDID"
status_is 0 "reinstalls with kernelstub"
called "kernelstub -d $SORTED_OLD_WORDS"
called "kernelstub -a $PARAMETERS"
check "does not overwrite the saved kernelstub configuration" grep -q '\["quiet"\]' "$ROOT/etc/kernelstub/configuration.before-edid"

pop ""
rm -r "$ROOT/etc/initramfs-tools"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs when the initramfs-tools hooks folder does not exist yet"
check "creates the hooks folder and the hook" test -x "$ROOT/etc/initramfs-tools/hooks/edid-virtual-monitor"

grub "quiet"
rm -r "$ROOT/etc/dracut.conf.d"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs when dracut.conf.d does not exist yet"
contains "$ROOT/etc/dracut.conf.d/90-edid-virtual-monitor.conf" "edid/virtual-monitor.bin" "creates the dracut folder and configuration"

pop ""
mkdir -p "$ROOT/etc/default"
printf 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"\n' > "$ROOT/etc/default/grub"
stub update-grub
run_script "$SCRIPT" "$EDID"
check "prefers kernelstub over GRUB" grep -qx 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' "$ROOT/etc/default/grub"
not_called update-grub

pop ""
rm "$STUBS/kernelstub"
run_script "$SCRIPT" "$EDID"
status_is 1 "kernelstub configuration without kernelstub is not used"

pop ', "drm.edid_firmware=HDMI-A-1:edid/old.bin", "drm.edid_firmware=HDMI-A-1:edid/old.bin"'
run_script "$SCRIPT" "$EDID"
check "removes a parameter listed twice once" grep -qx "kernelstub -d drm.edid_firmware=HDMI-A-1:edid/old.bin" "$CALLS"

# kernelstub -a adds the parameters at the end of the kernel options: after a -- there, the kernel
# would hand them to init. The script stops with nothing written
pop ', "drm.edid_firmware=DP-2:edid/mine.bin", "--", "single"'
cp "$ROOT/etc/kernelstub/configuration" "$CASE/configuration"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a -- in the kernel options of kernelstub"
contains "$ERRORS" "The kernel parameters would come after a -- word in the kernel options of $ROOT/etc/kernelstub/configuration, at whose end kernelstub adds them: the kernel hands the words after it to init." "names the -- of the kernel options"
contains "$ERRORS" "Add them by hand before the --: $FIRMWARE,DP-2:edid/mine.bin $VIDEO" "the parameters to add before the -- of kernelstub hold the user's entry"
check "leaves the kernelstub configuration as it was on a --" cmp "$CASE/configuration" "$ROOT/etc/kernelstub/configuration"
check "keeps no copy of the kernelstub configuration on a --" test ! -e "$ROOT/etc/kernelstub/configuration.before-edid"
not_called kernelstub
not_contains "$OUTPUT" "Adjusting the kernel parameters with kernelstub" "does not adjust kernelstub on a --"

echo "# connector"
pop ""
CONNECTOR=DP-1 run_script "$SCRIPT" "$EDID"
status_is 0 "installs on the CONNECTOR output"
called "kernelstub -a drm.edid_firmware=DP-1:edid/virtual-monitor.bin video=DP-1:e"

pop ""
CONNECTOR=DP-1 run_script "$SCRIPT" "$EDID" HDMI-A-2
status_is 0 "installs on the output given as argument"
called "kernelstub -a drm.edid_firmware=HDMI-A-2:edid/virtual-monitor.bin video=HDMI-A-2:e"
contains "$OUTPUT" "Done: HDMI-A-2 gets the virtual monitor" "says which output gets it"

echo "# mode"
# A virtual machine's output: video=OUTPUT:MODEe adds the size where the driver reads no EDID
pop ""
run_script "$SCRIPT" "$EDID" Virtual-1 2560x1440@60
status_is 0 "installs with a mode"
called "kernelstub -a drm.edid_firmware=Virtual-1:edid/virtual-monitor.bin video=Virtual-1:2560x1440@60e"
contains "$OUTPUT" "Done: Virtual-1 gets the virtual monitor" "says which output gets it with a mode"

raspberry boot/firmware/cmdline.txt "quiet drm.edid_firmware=Virtual-1:edid/virtual-monitor.bin video=Virtual-1:1920x1080@60e video=DP-2:e"
run_script "$SCRIPT" "$EDID" Virtual-1 2560x1440@75
status_is 0 "installs another mode"
check "replaces the video= of the earlier mode and keeps the other output's" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "quiet video=DP-2:e drm.edid_firmware=Virtual-1:edid/virtual-monitor.bin video=Virtual-1:2560x1440@75e"

run_script "$SCRIPT" "$EDID" Virtual-1
status_is 0 "installs without a mode after one"
check "without a mode, the video= word is video=OUTPUT:e again" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "quiet video=DP-2:e drm.edid_firmware=Virtual-1:edid/virtual-monitor.bin video=Virtual-1:e"

# Debian in a virtual machine: the update-grub file, which the script checks, has the mode
grub_drop_in "quiet"
stub update-grub
run_script "$SCRIPT" "$EDID" Virtual-1 2560x1440@60
status_is 0 "installs with a mode through update-grub"
check "the GRUB command line ends with the video= of the mode" test "$(grub_command_line)" = "console=tty1 drm.edid_firmware=Virtual-1:edid/virtual-monitor.bin video=Virtual-1:2560x1440@60e"

for mode in 2560x1440 x1440@60 2560x@60 2560x1440@ 2560-1440@60 a2560x1440@60 2560x1440@60a '2560x1440@60 rm'; do
    new_case
    run_script "$SCRIPT" "$EDID" Virtual-1 "$mode"
    status_is 1 "refuses the mode $mode"
    contains "$ERRORS" "Invalid MODE: $mode (like 2560x1440@60)" "says the mode $mode is invalid"
    check "copies nothing with the mode $mode" test ! -e "$ROOT/lib"
done

echo "# another output"
# The kernel takes the first entry whose name starts the output's name: DP-1 also names DP-10
raspberry boot/firmware/cmdline.txt "quiet drm.edid_firmware=DP-1:edid/mine.bin"
CONNECTOR=DP-10 run_script "$SCRIPT" "$EDID"
status_is 0 "installs on DP-10 next to a user's entry for DP-1"
check "puts our entry before the user's, which would name DP-10 too" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "quiet drm.edid_firmware=DP-10:edid/virtual-monitor.bin,DP-1:edid/mine.bin video=DP-10:e"

pop ', "drm.edid_firmware=DP-1:edid/mine.bin"'
CONNECTOR=DP-10 run_script "$SCRIPT" "$EDID"
called "kernelstub -a drm.edid_firmware=DP-10:edid/virtual-monitor.bin,DP-1:edid/mine.bin video=DP-10:e"

# Ours, DP-1, before a user's entry for DP-10 would name DP-10 too: that entry comes before ours
raspberry boot/firmware/cmdline.txt "quiet drm.edid_firmware=DP-2:edid/b.bin,DP-10:edid/mine.bin,DP-1-old.bin"
CONNECTOR=DP-1 run_script "$SCRIPT" "$EDID"
status_is 0 "installs on DP-1 next to a user's entry for DP-10"
check "puts the entry for DP-10 before ours, and the others, a file named after DP-1 too, after it" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "quiet drm.edid_firmware=DP-10:edid/mine.bin,DP-1:edid/virtual-monitor.bin,DP-2:edid/b.bin,DP-1-old.bin video=DP-1:e"

CONNECTOR=DP-1 run_script "$SCRIPT" "$EDID"
check "running again keeps the entry for DP-10 before ours" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "quiet drm.edid_firmware=DP-10:edid/mine.bin,DP-1:edid/virtual-monitor.bin,DP-2:edid/b.bin,DP-1-old.bin video=DP-1:e"

raspberry boot/firmware/cmdline.txt "quiet drm.edid_firmware=DP-20:edid/c.bin,DP-2:edid/b.bin"
CONNECTOR=DP-1 run_script "$SCRIPT" "$EDID"
status_is 0 "installs on DP-1 next to user's entries for DP-20 and DP-2"
check "a longer name that does not start with ours comes after ours" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "quiet drm.edid_firmware=DP-1:edid/virtual-monitor.bin,DP-20:edid/c.bin,DP-2:edid/b.bin video=DP-1:e"

raspberry boot/firmware/cmdline.txt "drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin video=HDMI-A-1:e video=DP-2:e quiet video=HDMI-A-2:e video=HDMI-A-3:e video=DP-3:e drm.edid_firmware=HDMI-A-2:edid/b.bin,edid/all.bin,DP-3:edid/ultrawide.bin,HDMI-A-3:edid/virtual-monitor.bin"
CONNECTOR=DP-1 run_script "$SCRIPT" "$EDID"
status_is 0 "reinstalls on another output"
check "drops our entries and video=OUTPUT:e of their outputs, and keeps the user's entries in ours" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "video=DP-2:e quiet video=HDMI-A-2:e drm.edid_firmware=DP-1:edid/virtual-monitor.bin,HDMI-A-2:edid/b.bin,edid/all.bin video=DP-1:e"

raspberry boot/firmware/cmdline.txt "drm.edid_firmware=DP-2:edid/kvm-1080p.bin video=DP-2:e drm.edid_firmware=HDMI-A-1:custom/edid/virtual-monitor.bin quiet drm.edid_firmware=DP-1:edid/old.bin"
CONNECTOR=DP-1 run_script "$SCRIPT" "$EDID"
status_is 0 "installs next to a user's own drm.edid_firmware="
check "keeps the user's entries, a file of the same name elsewhere too, and replaces the entry of this output" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "video=DP-2:e quiet drm.edid_firmware=DP-1:edid/virtual-monitor.bin,DP-2:edid/kvm-1080p.bin,HDMI-A-1:custom/edid/virtual-monitor.bin video=DP-1:e"

fedora "rhgb drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin video=HDMI-A-1:e video=DP-2:e"
CONNECTOR=DP-1 run_script "$SCRIPT" "$EDID"
status_is 0 "reinstalls on another output with grubby"
called "grubby --update-kernel=ALL --remove-args=drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin video=HDMI-A-1:e"
called "grubby --update-kernel=ALL --args=video=DP-2:e drm.edid_firmware=DP-1:edid/virtual-monitor.bin video=DP-1:e"
check "the boot entries keep the user's video=, and lose ours of the other output" test "$(grubby_arguments)" = "rhgb video=DP-2:e drm.edid_firmware=DP-1:edid/virtual-monitor.bin video=DP-1:e"

fedora "rhgb drm.edid_firmware=DP-2:edid/kvm-1080p.bin video=DP-2:e"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with grubby next to a user's own drm.edid_firmware="
called "grubby --update-kernel=ALL --remove-args=drm.edid_firmware=DP-2:edid/kvm-1080p.bin"
called "grubby --update-kernel=ALL --args=video=DP-2:e $FIRMWARE,DP-2:edid/kvm-1080p.bin $VIDEO"
check "the boot entries keep the user's video= and entry" test "$(grubby_arguments)" = "rhgb video=DP-2:e $FIRMWARE,DP-2:edid/kvm-1080p.bin $VIDEO"

pop ', "drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin", "video=HDMI-A-1:e", "video=DP-2:e"'
CONNECTOR=DP-1 run_script "$SCRIPT" "$EDID"
status_is 0 "reinstalls on another output with kernelstub"
called "kernelstub -d drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin video=HDMI-A-1:e"

pop ', "drm.edid_firmware=DP-2:edid/kvm-1080p.bin", "video=DP-2:e"'
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with kernelstub next to a user's own drm.edid_firmware="
called "kernelstub -d drm.edid_firmware=DP-2:edid/kvm-1080p.bin"
called "kernelstub -a $FIRMWARE,DP-2:edid/kvm-1080p.bin $VIDEO"

echo "# hooks of earlier versions"
armbian "extraargs=cma=256M"
mkdir -p "$ROOT/etc/dracut.conf.d"
echo old > "$ROOT/etc/initramfs-tools/hooks/edid-ultrawide"
echo old > "$ROOT/etc/dracut.conf.d/90-edid-ultrawide.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs over an earlier version"
check "removes the old initramfs hook" test ! -e "$ROOT/etc/initramfs-tools/hooks/edid-ultrawide"
check "removes the old dracut configuration" test ! -e "$ROOT/etc/dracut.conf.d/90-edid-ultrawide.conf"

new_case
CONNECTOR='HDMI-A-1 rm -rf /' run_script "$SCRIPT" "$EDID"
status_is 1 "refuses an invalid connector"
contains "$ERRORS" "Invalid CONNECTOR" "says the connector is invalid"
check "copies nothing with an invalid connector" test ! -e "$ROOT/lib"

echo "# boot image"
grub "quiet"
rm "$STUBS/dracut" "$STUBS/lsinitrd"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs without a boot image tool"
contains "$OUTPUT" "the kernel reads the EDID from /lib/firmware" "says there is no boot image to build"
not_contains "$OUTPUT" "Checking that the EDID is in the image" "checks no image"
called "update-grub"

armbian "extraargs=cma=256M"
stub lsinitramfs 'echo usr/lib/modules'
run_script "$SCRIPT" "$EDID"
status_is 1 "EDID outside the image fails"
contains "$ERRORS" "stopping before touching the boot setup" "stops before the boot setup"
check "leaves armbianEnv alone" test "$(line '^extraargs=' "$ROOT/boot/armbianEnv.txt")" = "extraargs=cma=256M"
check "keeps no backup without changes" test ! -e "$ROOT/boot/armbianEnv.txt.before-edid"

armbian "extraargs=cma=256M"
stub lsinitrd 'echo nothing'
run_script "$SCRIPT" "$EDID"
status_is 0 "lsinitrd without the EDID falls back to lsinitramfs"
contains "$OUTPUT" "ok (lsinitramfs)" "uses lsinitramfs after lsinitrd"

# The first lister that names the EDID is the one: the next ones do not run
grub "quiet"
stub lsinitramfs 'echo lib/firmware/edid/virtual-monitor.bin'
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with lsinitrd and lsinitramfs that both name the EDID"
check "names lsinitrd alone" grep -qx "    ok (lsinitrd)" "$OUTPUT"
not_called lsinitramfs

armbian "extraargs=cma=256M"
: > "$ROOT/boot/initramfs-linux.img"
stub lsinitcpio 'echo lib/firmware/edid/virtual-monitor.bin'
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with lsinitramfs and lsinitcpio that both name the EDID"
check "names lsinitramfs alone" grep -qx "    ok (lsinitramfs)" "$OUTPUT"
not_called lsinitcpio

# A real image lists thousands of files after the EDID; grep -q would stop reading and the lister
# would die of SIGPIPE, which pipefail turns into a failed check
armbian "extraargs=cma=256M"
stub lsinitramfs 'echo lib/firmware/edid/virtual-monitor.bin; index=0; while [ $index -lt 50000 ]; do echo usr/lib/modules/file-$index; index=$((index + 1)); done'
run_script "$SCRIPT" "$EDID"
status_is 0 "finds the EDID at the top of a long listing"
contains "$OUTPUT" "ok (lsinitramfs)" "accepts the long listing"

armbian "extraargs=cma=256M"
stub lsinitramfs 'echo lib/firmware/edid/virtual-monitor.bin; exit 1'
run_script "$SCRIPT" "$EDID"
status_is 0 "a lister that fails after printing the EDID still counts"

armbian "extraargs=cma=256M"
rm "$STUBS/lsinitramfs"
run_script "$SCRIPT" "$EDID"
status_is 1 "fails without lsinitrd and lsinitramfs"

echo "# GRUB on Fedora, openSUSE and Arch"
fedora "rhgb quiet"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs on Fedora"
check "adds GRUB_CMDLINE_LINUX_DEFAULT when only GRUB_CMDLINE_LINUX exists, to what sh has for it" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $PARAMETERS\""
check "keeps GRUB_CMDLINE_LINUX" grep -qx 'GRUB_CMDLINE_LINUX="rhgb quiet"' "$ROOT/etc/default/grub"
called "grubby --update-kernel=ALL --args=$PARAMETERS"
not_called "grubby --update-kernel=ALL --remove-args"
check "the boot entries get the parameters" test "$(grubby_arguments)" = "rhgb quiet $PARAMETERS"

fedora "rhgb quiet $OLD_WORDS video=DP-2:e"
run_script "$SCRIPT" "$EDID"
status_is 0 "reinstalls on Fedora"
called "grubby --update-kernel=ALL --remove-args=$SORTED_OLD_WORDS"
called "grubby --update-kernel=ALL --args=video=DP-2:e $PARAMETERS"
check "the boot entries keep the user's video= of another output" test "$(grubby_arguments)" = "rhgb quiet video=DP-2:e $PARAMETERS"

# grubby drops every video= when it adds ours: those of others, in the entries, GRUB_CMDLINE_LINUX
# and the first line of /etc/kernel/cmdline, go to it again, each once, in their order
fedora "rhgb quiet video=DP-2:1920x1080@60 drm.edid_firmware=DP-3:edid/a.bin video=efifb:nobgrt video=HDMI-A-1:D"
printf 'GRUB_TIMEOUT=5\nGRUB_CMDLINE_LINUX="rhgb quiet video=efifb:nobgrt video=vesafb:off"\n' > "$ROOT/etc/default/grub"
mkdir -p "$ROOT/etc/kernel"
printf '%s\n' 'root=UUID=abc video=DP-2:1920x1080@60 video=DP-4:e' 'video=DP-5:e' > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with grubby next to video= of other outputs"
called "grubby --update-kernel=ALL --args=video=DP-2:1920x1080@60 video=efifb:nobgrt video=vesafb:off video=DP-4:e $FIRMWARE,DP-3:edid/a.bin $VIDEO"
check "the boot entries keep every video= of others, ours last" test "$(grubby_arguments)" = "rhgb quiet video=DP-2:1920x1080@60 video=efifb:nobgrt video=vesafb:off video=DP-4:e $FIRMWARE,DP-3:edid/a.bin $VIDEO"

# A word whose key only ends in video (mymodule.video=) is no video= word: it stays where it is
fedora "rhgb mymodule.video=on quiet"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with grubby next to a word whose key ends in video"
called "grubby --update-kernel=ALL --args=$PARAMETERS"
check "the boot entries keep that word in its place" test "$(grubby_arguments)" = "rhgb mymodule.video=on quiet $PARAMETERS"

fedora "rhgb drm.edid_firmware=DP-2:edid/mine.bin"
printf 'GRUB_TIMEOUT=5\nGRUB_CMDLINE_LINUX="rhgb drm.edid_firmware=DP-2:edid/mine.bin"\n' > "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs on Fedora with a drm.edid_firmware= of the user's in GRUB_CMDLINE_LINUX"
check "puts the user's entry of GRUB_CMDLINE_LINUX in ours, which grub2-mkconfig puts after it, and keeps it there for the rescue entries" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' 'GRUB_CMDLINE_LINUX="rhgb drm.edid_firmware=DP-2:edid/mine.bin"' "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $FIRMWARE,DP-2:edid/mine.bin $VIDEO\"")"
check "keeps the original GRUB_CMDLINE_LINUX for the undo" grep -qx 'GRUB_CMDLINE_LINUX="rhgb drm.edid_firmware=DP-2:edid/mine.bin"' "$ROOT/etc/default/grub.before-edid"
called "grubby --update-kernel=ALL --remove-args=drm.edid_firmware=DP-2:edid/mine.bin"
called "grubby --update-kernel=ALL --args=$FIRMWARE,DP-2:edid/mine.bin $VIDEO"
check "the boot entries get ours with the user's entry" test "$(grubby_arguments)" = "rhgb $FIRMWARE,DP-2:edid/mine.bin $VIDEO"

# grubby adds the parameters at the end of the arguments of each entry: after a -- there, the kernel
# would hand them to init. The script stops with nothing written, also with the -- as the last word
for arguments in "root=UUID=abc ro -- single" "rhgb drm.edid_firmware=DP-2:edid/mine.bin quiet --"; do
    fedora "$arguments"
    cp "$ROOT/etc/default/grub" "$CASE/grub"
    run_script "$SCRIPT" "$EDID"
    status_is 1 "stops on a -- in the arguments of a boot entry of grubby ($arguments)"
    contains "$ERRORS" "The kernel parameters would come after a -- word in a boot entry that grubby --info=ALL lists, at whose end grubby adds them: the kernel hands the words after it to init." "names the -- of the boot entry ($arguments)"
    check "leaves /etc/default/grub as it was on a -- of grubby ($arguments)" cmp "$CASE/grub" "$ROOT/etc/default/grub"
    check "keeps no copy of /etc/default/grub on a -- of grubby ($arguments)" test ! -e "$ROOT/etc/default/grub.before-edid"
    check "leaves the boot entries as they were ($arguments)" test "$(grubby_arguments)" = "$arguments"
    not_called "grubby --update-kernel=ALL"
    not_contains "$OUTPUT" "Done" "does not say Done on a -- of grubby ($arguments)"
done

contains "$ERRORS" "Add them by hand before the --: $FIRMWARE,DP-2:edid/mine.bin $VIDEO" "the parameters to add before the -- of grubby hold the user's entry"

# With update-grub, grubby does not apply /etc/default/grub: its entries do not count
fedora "root=UUID=abc ro -- single"
stub update-grub
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with update-grub next to grubby entries with a --"
called "update-grub"
not_called "grubby --update-kernel=ALL"

grub "quiet"
rm "$STUBS/update-grub"
stub grub-mkconfig
printf 'GRUB_CMDLINE_LINUX="rootflags=x drm.edid_firmware=DP-2:edid/mine.bin video=HDMI-A-1:D"\n' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with grub-mkconfig and a drm.edid_firmware= of the user's in GRUB_CMDLINE_LINUX"
check "the last drm.edid_firmware= the kernel gets is ours, with the user's entry" test "$(grub_kernel_line)" = "rootflags=x drm.edid_firmware=DP-2:edid/mine.bin quiet $FIRMWARE,DP-2:edid/mine.bin $VIDEO"
contains "$OUTPUT" 'GRUB_CMDLINE_LINUX="rootflags=x drm.edid_firmware=DP-2:edid/mine.bin"' "shows GRUB_CMDLINE_LINUX"

grub "quiet"
rm "$STUBS/update-grub"
stub grub-mkconfig
printf '%s\n' 'GRUB_CMDLINE_LINUX="rhgb acpi_osi=\"Windows 2015\" drm.edid_firmware=DP-2:edid/a.bin"' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with grub-mkconfig and a GRUB_CMDLINE_LINUX with escaped quotes"
check "the last drm.edid_firmware= the kernel gets holds the user's entry of the value with escaped quotes" test "$(grub_kernel_line)" = "rhgb acpi_osi=\"Windows 2015\" drm.edid_firmware=DP-2:edid/a.bin quiet $FIRMWARE,DP-2:edid/a.bin $VIDEO"

grub_with_line 'GRUB_CMDLINE_LINUX_DEFAULT="quiet" # drm.edid_firmware=DP-2:edid/old-tv.bin'
rm "$STUBS/update-grub"
stub grub-mkconfig
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with grub-mkconfig and a drm.edid_firmware= in a comment after the value"
check "takes no entry from the comment, which stays as it is" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet $PARAMETERS\" # drm.edid_firmware=DP-2:edid/old-tv.bin"

grub "quiet"
rm "$STUBS/update-grub"
stub grub-mkconfig
printf 'GRUB_CMDLINE_LINUX="rootflags=x drm.edid_firmware=HDMI-A-1:edid/virtual-monitor.bin,DP-2:edid/mine.bin video=HDMI-A-1:e"\n' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with grub-mkconfig and our parameters of an earlier version in GRUB_CMDLINE_LINUX"
check "GRUB_CMDLINE_LINUX keeps only the user's entry" grep -qx 'GRUB_CMDLINE_LINUX="rootflags=x drm.edid_firmware=DP-2:edid/mine.bin"' "$ROOT/etc/default/grub"
check "the kernel gets ours last, with the user's entry" test "$(grub_kernel_line)" = "rootflags=x drm.edid_firmware=DP-2:edid/mine.bin quiet $FIRMWARE,DP-2:edid/mine.bin $VIDEO"

grub "quiet drm.edid_firmware=HDMI-A-10:edid/mine.bin"
rm "$STUBS/update-grub"
stub grub-mkconfig
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with grub-mkconfig next to a user's entry for HDMI-A-10"
check "GRUB_CMDLINE_LINUX_DEFAULT gets the entry for HDMI-A-10 before ours" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet drm.edid_firmware=HDMI-A-10:edid/mine.bin,HDMI-A-1:edid/virtual-monitor.bin $VIDEO\""

fedora "rhgb quiet"
printf 'GRUB_TIMEOUT=5\nGRUB_CMDLINE_LINUX="rhgb quiet"' > "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
check "adds GRUB_CMDLINE_LINUX_DEFAULT on a line of its own after a last line with no line break" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' 'GRUB_CMDLINE_LINUX="rhgb quiet"' "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $PARAMETERS\"")"

fedora "rhgb quiet"
printf '#GRUB_CMDLINE_LINUX_DEFAULT="quiet video=HDMI-A-1:D"\n' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
check "a commented GRUB_CMDLINE_LINUX_DEFAULT is not the setting" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' 'GRUB_CMDLINE_LINUX="rhgb quiet"' '#GRUB_CMDLINE_LINUX_DEFAULT="quiet video=HDMI-A-1:D"' "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $PARAMETERS\"")"

# sh still gives GRUB_CMDLINE_LINUX_DEFAULT the value of a line that sets it on a condition
grub_with_line '[ -e /nonexistent ] || GRUB_CMDLINE_LINUX_DEFAULT="quiet nomodeset"'
rm "$STUBS/update-grub"
stub grub-mkconfig
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with GRUB_CMDLINE_LINUX_DEFAULT set only on a condition"
check "adds the parameters to what the condition set, which stays" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' '[ -e /nonexistent ] || GRUB_CMDLINE_LINUX_DEFAULT="quiet nomodeset"' "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT $PARAMETERS\"")"
check "grub-mkconfig reads the value of the condition and the parameters" test "$(source "$ROOT/etc/default/grub"; echo "$GRUB_CMDLINE_LINUX_DEFAULT")" = "quiet nomodeset $PARAMETERS"
cp "$ROOT/etc/default/grub" "$CASE/grub.first-run"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs again with GRUB_CMDLINE_LINUX_DEFAULT set only on a condition"
check "a second run leaves /etc/default/grub as the first one did" cmp "$CASE/grub.first-run" "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID" DP-1
status_is 0 "installs on another output with GRUB_CMDLINE_LINUX_DEFAULT set only on a condition"
check "the line it added gets the parameters of the other output in place of ours" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' '[ -e /nonexistent ] || GRUB_CMDLINE_LINUX_DEFAULT="quiet nomodeset"' 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT drm.edid_firmware=DP-1:edid/virtual-monitor.bin video=DP-1:e"')"

# The kernel keeps only the last drm.edid_firmware=: a line after ours can add one on a condition
grub_with_line 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"'
printf '%s\n' '[ -e /nonexistent ] || GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT drm.edid_firmware=DP-2:edid/a.bin"' >> "$ROOT/etc/default/grub"
cp "$ROOT/etc/default/grub" "$CASE/grub"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when a line after ours adds a drm.edid_firmware= on a condition"
contains "$ERRORS" "A drm.edid_firmware= or a video=HDMI-A-1: would come after ours in GRUB_CMDLINE_LINUX_DEFAULT in $ROOT/etc/default/grub: the kernel keeps only the last one of each." "says a drm.edid_firmware= would come after ours"
contains "$ERRORS" "Put them by hand in place of that one (they hold the entries of a drm.edid_firmware=): $FIRMWARE,DP-2:edid/a.bin $VIDEO" "gives the parameters with the entries of the later one"
not_contains "$ERRORS" "a -- word" "does not blame a -- for the later drm.edid_firmware="
not_contains "$ERRORS" "spans lines" "does not blame a value it cannot read for the later drm.edid_firmware="
check "leaves GRUB as it was when a later line adds a drm.edid_firmware=" cmp "$CASE/grub" "$ROOT/etc/default/grub"
not_called update-grub

grub_with_line 'GRUB_CMDLINE_LINUX="drm.edid_firmware=DP-2:edid/a.bin"'
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "a drm.edid_firmware= before ours is no later one"

# The kernel keeps the last video= of an output: a line after ours can add one on a condition
grub_with_line 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"'
printf '%s\n' '[ -e /nonexistent ] || GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT video=HDMI-A-1:d"' >> "$ROOT/etc/default/grub"
cp "$ROOT/etc/default/grub" "$CASE/grub"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when a line after ours adds a video= of the output on a condition"
contains "$ERRORS" "A drm.edid_firmware= or a video=HDMI-A-1: would come after ours in GRUB_CMDLINE_LINUX_DEFAULT in $ROOT/etc/default/grub" "says a video= of the output would come after ours"
contains "$ERRORS" "Put them by hand in place of that one (they hold the entries of a drm.edid_firmware=): $PARAMETERS" "gives the parameters for the later video="
check "leaves GRUB as it was when a later line adds a video= of the output" cmp "$CASE/grub" "$ROOT/etc/default/grub"
not_called update-grub

# The kernel hands the words after -- to init
grub "quiet -- splash $PARAMETERS"
rm "$STUBS/update-grub"
stub grub-mkconfig
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a -- in GRUB_CMDLINE_LINUX_DEFAULT"
check "puts the parameters before the --, and takes those of an earlier run from after it" test "$(line '^GRUB_CMDLINE_LINUX_DEFAULT=' "$ROOT/etc/default/grub")" = "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet $PARAMETERS -- splash\""

fedora "nodrm.edid_firmware=keep drm.edid_firmware=HDMI-A-1:edid/old.bin quiet drm.edid_firmware=HDMI-A-1:edid/old.bin"
run_script "$SCRIPT" "$EDID"
check "removes each old parameter once, and only those" grep -qx "grubby --update-kernel=ALL --remove-args=drm.edid_firmware=HDMI-A-1:edid/old.bin" "$CALLS"
check "the boot entries keep the word that only ends like ours" test "$(grubby_arguments)" = "nodrm.edid_firmware=keep quiet $PARAMETERS"

grub "quiet"
rm "$STUBS/update-grub"
stub grub2-mkconfig
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with grub2-mkconfig (openSUSE)"
called "grub2-mkconfig -o $ROOT/boot/grub2/grub.cfg"

grub "quiet"
rm "$STUBS/update-grub"
stub grub-mkconfig
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with grub-mkconfig (Arch)"
called "grub-mkconfig -o $ROOT/boot/grub/grub.cfg"

grub "quiet drm.edid_firmware=DP-2:edid/mine.bin"
rm "$STUBS/update-grub"
run_script "$SCRIPT" "$EDID"
status_is 1 "fails with no tool to apply GRUB"
contains "$ERRORS" "Neither update-grub, grubby, grub2-mkconfig nor grub-mkconfig found to apply $ROOT/etc/default/grub, which stays as it is." "names the missing tools"
contains "$ERRORS" "Add to GRUB_CMDLINE_LINUX_DEFAULT there, then write grub.cfg again: $FIRMWARE,DP-2:edid/mine.bin $VIDEO" "gives the parameters to add by hand, with the user's entry"
check "leaves /etc/default/grub as it was" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet drm.edid_firmware=DP-2:edid/mine.bin"')"
check "keeps no copy of /etc/default/grub" test ! -e "$ROOT/etc/default/grub.before-edid"
not_contains "$ERRORS" "No boot setup found" "with only /etc/default/grub, names GRUB rather than no boot setup"

# /etc/default/grub stays after GRUB is removed: with no tool to apply it, it does not count, and the
# boot setups after GRUB get the parameters (WHAT THE CASE ADDS:THE FILE THAT GETS THEM)
uboot_after_grub() {
    mkdir -p "$ROOT/etc/default"
    printf '%s\n' 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
    stub u-boot-update "$UBOOT_UPDATE"
}

extlinux_after_grub() {
    mkdir -p "$ROOT/boot/extlinux"
    printf '%s\n' 'label linux' '  append root=/dev/mmcblk0p2 ro quiet' > "$ROOT/boot/extlinux/extlinux.conf"
}

loader_after_grub() {
    loader_entry "quiet"
}

for setup_case in uboot_after_grub:boot/extlinux/extlinux.conf extlinux_after_grub:boot/extlinux/extlinux.conf loader_after_grub:boot/loader/entries/linux.conf; do
    grub "quiet"
    rm "$STUBS/update-grub"
    "${setup_case%%:*}"
    run_script "$SCRIPT" "$EDID"
    status_is 0 "with /etc/default/grub and no tool to apply it, installs in the boot setup after GRUB (${setup_case%%:*})"
    check "the boot setup after GRUB gets the parameters (${setup_case%%:*})" grep -q " $PARAMETERS\$" "$ROOT/${setup_case#*:}"
    check "leaves /etc/default/grub as it was (${setup_case%%:*})" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"')"
    check "keeps no copy of /etc/default/grub (${setup_case%%:*})" test ! -e "$ROOT/etc/default/grub.before-edid"
    not_contains "$ERRORS" "Neither update-grub" "does not stop on the tools of GRUB (${setup_case%%:*})"
done

# A GRUB_CMDLINE_LINUX_DEFAULT line can add to the one before: grub-mkconfig sees the last value
grub "quiet drm.edid_firmware=DP-1:edid/mine.bin,HDMI-A-1:edid/virtual-monitor.bin video=HDMI-A-1:e"
printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT splash drm.edid_firmware=DP-2:edid/b.bin"' '# GRUB_CMDLINE_LINUX_DEFAULT="drm.edid_firmware=DP-9:edid/commented.bin"' >> "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a GRUB_CMDLINE_LINUX_DEFAULT that adds to the one before"
check "drops the old parameters from both lines and adds ours, with the entries of both, to the last" test "$(cat "$ROOT/etc/default/grub")" = "$(printf '%s\n' 'GRUB_TIMEOUT=5' 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' "GRUB_CMDLINE_LINUX_DEFAULT=\"\$GRUB_CMDLINE_LINUX_DEFAULT splash $FIRMWARE,DP-1:edid/mine.bin,DP-2:edid/b.bin $VIDEO\"" '# GRUB_CMDLINE_LINUX_DEFAULT="drm.edid_firmware=DP-9:edid/commented.bin"')"
check "the value grub-mkconfig reads has one drm.edid_firmware=, ours" test "$(source "$ROOT/etc/default/grub"; echo "$GRUB_CMDLINE_LINUX_DEFAULT")" = "quiet splash $FIRMWARE,DP-1:edid/mine.bin,DP-2:edid/b.bin $VIDEO"

echo "# mkinitcpio (Arch)"
arch
mkdir -p "$ROOT/boot/loader/entries"
printf 'title Arch Linux\nlinux /vmlinuz-linux\noptions root=UUID=abc rw\n' > "$ROOT/boot/loader/entries/arch.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs on Arch"
check "adds the EDID to mkinitcpio, and nothing else" test "$(cat "$ROOT/etc/mkinitcpio.conf.d/virtual-monitor.conf")" = "FILES+=(/lib/firmware/edid/virtual-monitor.bin)"
called "mkinitcpio -P"
called "lsinitcpio $ROOT/boot/initramfs-linux.img"
not_called "lsinitcpio $ROOT/boot/initramfs-linux-fallback.img"
contains "$OUTPUT" "ok (lsinitcpio)" "checks the image with lsinitcpio"

arch
stub lsinitcpio 'echo usr/lib/modules'
mkdir -p "$ROOT/boot/loader/entries"
printf 'linux /vmlinuz-linux\noptions root=UUID=abc\n' > "$ROOT/boot/loader/entries/arch.conf"
run_script "$SCRIPT" "$EDID"
status_is 1 "mkinitcpio image without the EDID fails"
check "leaves the entry alone" grep -qx 'options root=UUID=abc' "$ROOT/boot/loader/entries/arch.conf"

echo "# systemd-boot"
arch
mkdir -p "$ROOT/boot/loader/entries" "$ROOT/efi/loader/entries" "$ROOT/etc/kernel"
printf 'title Arch Linux\nlinux /vmlinuz-linux\noptions root=UUID=abc rw video=HDMI-A-1:D\n' > "$ROOT/boot/loader/entries/arch.conf"
printf 'title Fallback\nlinux /vmlinuz-linux\n#options quiet\n' > "$ROOT/efi/loader/entries/fallback.conf"
echo "root=UUID=abc rw" > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with systemd-boot"
check "replaces the parameters in the entry" grep -qx "options root=UUID=abc rw $PARAMETERS" "$ROOT/boot/loader/entries/arch.conf"
check "keeps the other lines of the entry" grep -qx 'linux /vmlinuz-linux' "$ROOT/boot/loader/entries/arch.conf"
check "adds an options line to an entry without one" grep -qx "options $PARAMETERS" "$ROOT/efi/loader/entries/fallback.conf"
check "leaves a commented options line alone" grep -qx "#options quiet" "$ROOT/efi/loader/entries/fallback.conf"
check "keeps the original entry" grep -qx 'options root=UUID=abc rw video=HDMI-A-1:D' "$ROOT/boot/loader/entries/arch.conf.before-edid"
check "adds the parameters to /etc/kernel/cmdline" grep -qx "root=UUID=abc rw $PARAMETERS" "$ROOT/etc/kernel/cmdline"

run_script "$SCRIPT" "$EDID"
check "does not duplicate the parameters in the entry" grep -qx "options root=UUID=abc rw $PARAMETERS" "$ROOT/boot/loader/entries/arch.conf"
check "does not overwrite the saved entry" grep -qx 'options root=UUID=abc rw video=HDMI-A-1:D' "$ROOT/boot/loader/entries/arch.conf.before-edid"

arch
mkdir -p "$ROOT/boot/loader/entries"
printf 'title Linux with debug options here\nlinux /vmlinuz\noptions quiet\nsort-key debug options last\n' > "$ROOT/boot/loader/entries/debug.conf"
run_script "$SCRIPT" "$EDID"
check "changes the options line, not a title or sort key that names options, after it too" test "$(cat "$ROOT/boot/loader/entries/debug.conf")" = "$(printf '%s\n' 'title Linux with debug options here' 'linux /vmlinuz' "options quiet $PARAMETERS" 'sort-key debug options last')"

# Entries that start something else than Linux: memtest, Windows, an EFI shell
arch
loader_entry "root=UUID=abc"
printf 'title Memtest86+, which tests a linux machine too\nefi /memtest86+/memtest.efi\n' > "$ROOT/boot/loader/entries/memtest.conf"
printf 'title Windows\nefi /EFI/Microsoft/Boot/bootmgfw.efi\n' > "$ROOT/boot/loader/entries/windows.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with entries that do not start Linux"
check "sets the Linux entry" grep -qx "options root=UUID=abc $PARAMETERS" "$ROOT/boot/loader/entries/linux.conf"
check "leaves an entry with no linux line alone, a title that names linux too" test "$(cat "$ROOT/boot/loader/entries/memtest.conf")" = "$(printf '%s\n' 'title Memtest86+, which tests a linux machine too' 'efi /memtest86+/memtest.efi')"
check "leaves the Windows entry alone" test ! -e "$ROOT/boot/loader/entries/windows.conf.before-edid"

no_boot_image
mkdir -p "$ROOT/boot/loader/entries"
printf 'title Windows\nefi /EFI/Microsoft/Boot/bootmgfw.efi\n' > "$ROOT/boot/loader/entries/windows.conf"
run_script "$SCRIPT" "$EDID"
status_is 1 "entries that do not start Linux are no boot setup"
contains "$ERRORS" "No boot setup found" "with only a Windows entry, finds no boot setup"

arch
mkdir -p "$ROOT/boot/efi/loader/entries"
printf 'linux /vmlinuz\noptions quiet\n' > "$ROOT/boot/efi/loader/entries/opensuse.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with entries in /boot/efi and no /etc/kernel/cmdline"
check "changes the entry in /boot/efi" grep -qx "options quiet $PARAMETERS" "$ROOT/boot/efi/loader/entries/opensuse.conf"
check "creates no /etc/kernel/cmdline" test ! -e "$ROOT/etc/kernel/cmdline"

arch
loader_entry "root=UUID=abc"
mkdir -p "$ROOT/etc/kernel"
printf 'root=UUID=abc rw\nquiet drm.edid_firmware=HDMI-A-1:edid/old.bin\n' > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with /etc/kernel/cmdline on two lines"
check "adds the parameters to the first line and drops the old ones from every line" test "$(cat "$ROOT/etc/kernel/cmdline")" = "$(printf '%s\n' "root=UUID=abc rw $PARAMETERS" 'quiet')"

arch
loader_entry "root=UUID=abc"
mkdir -p "$ROOT/etc/kernel"
printf 'root=UUID=abc rw drm.edid_firmware=HDMI-A-1:edid/old.bin\nquiet drm.edid_firmware=DP-1:edid/mine.bin\nsplash\n' > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a user's entry on the second line of /etc/kernel/cmdline"
check "keeps the user's entry of the second line in ours, on the first line" test "$(cat "$ROOT/etc/kernel/cmdline")" = "$(printf '%s\n' "root=UUID=abc rw $FIRMWARE,DP-1:edid/mine.bin $VIDEO" 'quiet' 'splash')"

run_script "$SCRIPT" "$EDID"
check "running again keeps /etc/kernel/cmdline as it was" test "$(cat "$ROOT/etc/kernel/cmdline")" = "$(printf '%s\n' "root=UUID=abc rw $FIRMWARE,DP-1:edid/mine.bin $VIDEO" 'quiet' 'splash')"

# systemd-boot joins the options lines of an entry: one drm.edid_firmware= for all, on the first one
arch
mkdir -p "$ROOT/boot/loader/entries"
printf '%s\n' 'title Linux' 'linux /vmlinuz' 'options root=UUID=abc drm.edid_firmware=DP-1:edid/mine.bin,DP-2:edid/virtual-monitor.bin' 'options quiet video=DP-2:e' 'options splash drm.edid_firmware=DP-3:edid/b.bin' 'initrd /initrd.img' > "$ROOT/boot/loader/entries/linux.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in an entry with several options lines"
check "drops the old parameters from every options line, video= of an output named on another line too, and adds ours with the entries of all to the first" test "$(cat "$ROOT/boot/loader/entries/linux.conf")" = "$(printf '%s\n' 'title Linux' 'linux /vmlinuz' "options root=UUID=abc $FIRMWARE,DP-1:edid/mine.bin,DP-3:edid/b.bin $VIDEO" 'options quiet' 'options splash' 'initrd /initrd.img')"

run_script "$SCRIPT" "$EDID"
check "running again keeps the entry as it was" test "$(cat "$ROOT/boot/loader/entries/linux.conf")" = "$(printf '%s\n' 'title Linux' 'linux /vmlinuz' "options root=UUID=abc $FIRMWARE,DP-1:edid/mine.bin,DP-3:edid/b.bin $VIDEO" 'options quiet' 'options splash' 'initrd /initrd.img')"

# The kernel hands the words after a -- to init, and so the words of the options lines after it
arch
mkdir -p "$ROOT/boot/loader/entries"
printf '%s\n' 'title Linux' 'linux /vmlinuz' 'options root=UUID=abc -- single' 'options quiet' > "$ROOT/boot/loader/entries/linux.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in an entry with a -- on its first options line"
check "puts the parameters before the --, not on a later options line, whose words go to init" test "$(cat "$ROOT/boot/loader/entries/linux.conf")" = "$(printf '%s\n' 'title Linux' 'linux /vmlinuz' "options root=UUID=abc $PARAMETERS -- single" 'options quiet')"

arch
loader_entry "root=UUID=abc"
mkdir -p "$ROOT/etc/kernel"
: > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with an empty /etc/kernel/cmdline"
check "writes the parameters in the empty /etc/kernel/cmdline" test "$(cat "$ROOT/etc/kernel/cmdline")" = "$PARAMETERS"

arch
loader_entry "root=UUID=abc"
mkdir -p "$ROOT/etc/kernel"
printf '%s\n' '# drm.edid_firmware=HDMI-A-1:edid/old.bin was here' 'root=UUID=abc rw systemd.setenv=TAG=#1' > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a comment in /etc/kernel/cmdline"
check "leaves the comment as it is and sets the line after it, # inside an argument too" test "$(cat "$ROOT/etc/kernel/cmdline")" = "$(printf '%s\n' '# drm.edid_firmware=HDMI-A-1:edid/old.bin was here' "root=UUID=abc rw systemd.setenv=TAG=#1 $PARAMETERS")"

arch
loader_entry "root=UUID=abc"
mkdir -p "$ROOT/etc/kernel"
printf '  # nothing yet\n' > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with only a comment in /etc/kernel/cmdline"
check "puts the parameters on a new line after the comment" test "$(cat "$ROOT/etc/kernel/cmdline")" = "$(printf '%s\n' '  # nothing yet' "$PARAMETERS")"

# kernel-install writes the entries of new kernels from /etc/kernel/cmdline, and without it from
# the running command line, which lacks the parameters until the reboot
loader_with_kernel_install() {
    arch
    loader_entry "root=UUID=abc rw"
    loader_information "systemd-boot 256.7"
    stub kernel-install
    mkdir -p "$ROOT/proc"
    echo "BOOT_IMAGE=/vmlinuz root=UUID=abc rw initrd=\\initrd.img quiet" > "$ROOT/proc/cmdline"
}

loader_with_kernel_install
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with systemd-boot and kernel-install, and no /etc/kernel/cmdline"
check "writes /etc/kernel/cmdline from the running command line, with the parameters" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw quiet $PARAMETERS"
check "marks that the script wrote /etc/kernel/cmdline for kernel-install" test -e "$ROOT/etc/kernel/cmdline.absent-before-edid"
check "keeps no copy of the /etc/kernel/cmdline it wrote for kernel-install" test ! -e "$ROOT/etc/kernel/cmdline.before-edid"
check "still sets the entry" grep -qx "options root=UUID=abc rw $PARAMETERS" "$ROOT/boot/loader/entries/linux.conf"

run_script "$SCRIPT" "$EDID"
check "running again keeps the /etc/kernel/cmdline it wrote for kernel-install as it was" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw quiet $PARAMETERS"
check "running again keeps no copy of it" test ! -e "$ROOT/etc/kernel/cmdline.before-edid"

loader_with_kernel_install
mkdir -p "$ROOT/etc/kernel"
echo "root=UUID=mine" > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with systemd-boot, kernel-install and an /etc/kernel/cmdline of the user's"
check "adds the parameters to the user's /etc/kernel/cmdline, not the running command line" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=mine $PARAMETERS"
check "an /etc/kernel/cmdline that was there gets no absence mark" test ! -e "$ROOT/etc/kernel/cmdline.absent-before-edid"

loader_with_kernel_install
rm "$ROOT/proc/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 1 "with kernel-install, stops when the running command line cannot be read"
check "leaves the entry alone when the running command line cannot be read" grep -qx "options root=UUID=abc rw" "$ROOT/boot/loader/entries/linux.conf"
check "writes no /etc/kernel/cmdline for kernel-install without the running command line" test ! -e "$ROOT/etc/kernel/cmdline"

echo "# systemd-boot or GRUB"
fedora "rhgb quiet"
loader_entry "root=UUID=abc rhgb"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with GRUB and boot entries (Fedora)"
called "grubby --update-kernel=ALL --args=$PARAMETERS"
check "leaves the boot entries to grubby" grep -qx 'options root=UUID=abc rhgb' "$ROOT/boot/loader/entries/linux.conf"

grub "quiet"
loader_entry "root=UUID=abc"
loader_information "systemd-boot 256.7"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with systemd-boot when it started the machine, GRUB installed or not"
check "sets the systemd-boot entry" grep -qx "options root=UUID=abc $PARAMETERS" "$ROOT/boot/loader/entries/linux.conf"
check "leaves GRUB alone when systemd-boot started the machine" grep -qx 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' "$ROOT/etc/default/grub"
not_called update-grub

grub "quiet"
loader_entry "root=UUID=abc"
loader_information "GRUB 2.12"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with GRUB 2.12, which names itself too"
called "update-grub"
check "with GRUB as the boot loader, leaves the entries alone" grep -qx 'options root=UUID=abc' "$ROOT/boot/loader/entries/linux.conf"

grub "quiet"
loader_information "systemd-boot 256.7"
run_script "$SCRIPT" "$EDID"
status_is 0 "systemd-boot with no entries found falls back to GRUB"
called "update-grub"

echo "# Raspberry Pi"
raspberry boot/firmware/cmdline.txt "console=serial0,115200 root=PARTUUID=abc rootwait drm.edid_firmware=HDMI-A-1:edid/old.bin"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs on Raspberry Pi OS"
check "replaces the parameters in cmdline.txt" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "console=serial0,115200 root=PARTUUID=abc rootwait $PARAMETERS"
check "keeps the original cmdline.txt" grep -q 'edid/old.bin' "$ROOT/boot/firmware/cmdline.txt.before-edid"

run_script "$SCRIPT" "$EDID"
check "keeps cmdline.txt on one line" test "$(wc -l < "$ROOT/boot/firmware/cmdline.txt" | tr -d ' ')" = 1
check "does not duplicate the parameters in cmdline.txt" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "console=serial0,115200 root=PARTUUID=abc rootwait $PARAMETERS"

raspberry boot/cmdline.txt "root=/dev/mmcblk0p2 rootwait"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with the older /boot/cmdline.txt"
check "changes /boot/cmdline.txt" test "$(cat "$ROOT/boot/cmdline.txt")" = "root=/dev/mmcblk0p2 rootwait $PARAMETERS"

raspberry boot/firmware/cmdline.txt "root=/dev/mmcblk0p2"
rm "$STUBS/update-initramfs" "$STUBS/lsinitramfs"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs on a Raspberry Pi with no initramfs"
check "still sets cmdline.txt" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "root=/dev/mmcblk0p2 $PARAMETERS"

raspberry boot/firmware/cmdline.txt "  console=serial0,115200 root=PARTUUID=abc "
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with blanks around cmdline.txt"
check "drops the blanks around the arguments" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "console=serial0,115200 root=PARTUUID=abc $PARAMETERS"

# The kernel hands the words after -- to init: the parameters go before it
raspberry boot/firmware/cmdline.txt "console=tty1 root=/dev/mmcblk0p2 -- splash"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a -- in cmdline.txt"
check "puts the parameters before the -- of cmdline.txt and keeps what follows it" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "console=tty1 root=/dev/mmcblk0p2 $PARAMETERS -- splash"

raspberry boot/firmware/cmdline.txt "console=tty1 -- splash $PARAMETERS -- single"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with the parameters of an earlier run after a -- in cmdline.txt"
check "takes the parameters from after the --, before the first one" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "console=tty1 $PARAMETERS -- splash -- single"

raspberry boot/firmware/cmdline.txt "-- splash"
run_script "$SCRIPT" "$EDID"
check "puts the parameters before a -- at the start of cmdline.txt" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "$PARAMETERS -- splash"

# Debian's own images: raspi-firmware writes cmdline.txt at every update-initramfs, from its settings
# and /etc/default/raspi-extra-cmdline: its hook of initramfs-tools runs the one of the kernel, which
# writes the file (as raspi-firmware 1.20210303 to 1.20260915 do)
RASPI_FIRMWARE_HOOK='[ -e "$ROOT/etc/initramfs/post-update.d/z50-raspi-firmware" ] && echo "console=tty0 root=/dev/mmcblk0p2 rw rootwait $(cat "$ROOT/etc/default/raspi-extra-cmdline" 2>/dev/null)" > "$ROOT/boot/firmware/cmdline.txt"; exit 0'
raspi_firmware() {
    raspberry boot/firmware/cmdline.txt "console=tty0 root=/dev/mmcblk0p2 rw rootwait"
    mkdir -p "$ROOT/etc/initramfs/post-update.d" "$ROOT/etc/kernel/postinst.d" "$ROOT/etc/default"
    printf '#!/bin/sh\nDEB_MAINT_PARAMS=configure /etc/kernel/postinst.d/z50-raspi-firmware\n' > "$ROOT/etc/initramfs/post-update.d/z50-raspi-firmware"
    printf '#!/bin/sh\ncmdline_custom="/etc/default/raspi-extra-cmdline"\nif [ -f "$cmdline_custom" ] ; then\n  post_cmdline=$(cat $cmdline_custom)\nfi\n' > "$ROOT/etc/kernel/postinst.d/z50-raspi-firmware"
    stub update-initramfs "ROOT=\"$ROOT\"; $RASPI_FIRMWARE_HOOK"
}

raspi_firmware
run_script "$SCRIPT" "$EDID"
status_is 0 "installs on Debian's Raspberry Pi images"
check "puts the parameters in raspi-extra-cmdline, which the script made" test "$(cat "$ROOT/etc/default/raspi-extra-cmdline")" = "$PARAMETERS"
check "keeps the empty raspi-extra-cmdline it started from" test "$(wc -c < "$ROOT/etc/default/raspi-extra-cmdline.before-edid" | tr -d ' ')" = 0
check "update-initramfs wrote them in cmdline.txt" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "console=tty0 root=/dev/mmcblk0p2 rw rootwait $PARAMETERS"
check "runs update-initramfs again after setting raspi-extra-cmdline" test "$(grep -c "^update-initramfs -u -k $KERNEL_VERSION$" "$CALLS")" = 2
check "edits no cmdline.txt itself" test ! -e "$ROOT/boot/firmware/cmdline.txt.before-edid"
contains "$OUTPUT" "Writing $ROOT/boot/firmware/cmdline.txt again with update-initramfs" "says update-initramfs writes cmdline.txt"

run_script "$SCRIPT" "$EDID"
check "running again keeps raspi-extra-cmdline as it was" test "$(cat "$ROOT/etc/default/raspi-extra-cmdline")" = "$PARAMETERS"

raspi_firmware
printf 'quiet drm.edid_firmware=DP-1:edid/mine.bin\n' > "$ROOT/etc/default/raspi-extra-cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a raspi-extra-cmdline of the user's"
check "keeps the user's arguments and entries in raspi-extra-cmdline" test "$(cat "$ROOT/etc/default/raspi-extra-cmdline")" = "quiet $FIRMWARE,DP-1:edid/mine.bin $VIDEO"
check "keeps the user's raspi-extra-cmdline" test "$(cat "$ROOT/etc/default/raspi-extra-cmdline.before-edid")" = "quiet drm.edid_firmware=DP-1:edid/mine.bin"

# raspi-firmware ends the line of cmdline.txt with raspi-extra-cmdline as it is, its other lines
# after it, and the firmware reads only the first line: the parameters go on the first line of
# raspi-extra-cmdline, and the other lines stay where they are
raspi_firmware
printf '%s\n' 'quiet' '# set to 1 for single user' > "$ROOT/etc/default/raspi-extra-cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a raspi-extra-cmdline of arguments and a comment"
check "adds the parameters to the first line and leaves the comment after it" test "$(cat "$ROOT/etc/default/raspi-extra-cmdline")" = "$(printf '%s\n' "quiet $PARAMETERS" '# set to 1 for single user')"
check "the first line of cmdline.txt gets the parameters, and no word of the comment" test "$(head -n 1 "$ROOT/boot/firmware/cmdline.txt")" = "console=tty0 root=/dev/mmcblk0p2 rw rootwait quiet $PARAMETERS"

# A comment on the first line would hand its words to init with the parameters
raspi_firmware
printf '# extra arguments\n' > "$ROOT/etc/default/raspi-extra-cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a raspi-extra-cmdline of only a comment"
check "puts the parameters on a new line before the comment, which stays as it is" test "$(cat "$ROOT/etc/default/raspi-extra-cmdline")" = "$(printf '%s\n' "$PARAMETERS" '# extra arguments')"
check "the first line of cmdline.txt gets the parameters, and the comment goes to a line the firmware does not read" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "$(printf '%s\n' "console=tty0 root=/dev/mmcblk0p2 rw rootwait $PARAMETERS" '# extra arguments')"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs again with the parameters before the comment of raspi-extra-cmdline"
check "running again keeps the parameters on their line before the comment" test "$(cat "$ROOT/etc/default/raspi-extra-cmdline")" = "$(printf '%s\n' "$PARAMETERS" '# extra arguments')"

raspi_firmware
: > "$ROOT/etc/default/raspi-extra-cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with an empty raspi-extra-cmdline"
check "puts the parameters in the empty raspi-extra-cmdline" test "$(cat "$ROOT/etc/default/raspi-extra-cmdline")" = "$PARAMETERS"

raspi_firmware
printf '%s\n' 'quiet  cma=256M' '' ' drm.edid_firmware=DP-1:edid/mine.bin video=HDMI-A-1:D' > "$ROOT/etc/default/raspi-extra-cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a raspi-extra-cmdline over several lines"
check "rewrites only the first line of raspi-extra-cmdline, which the firmware reads" test "$(cat "$ROOT/etc/default/raspi-extra-cmdline")" = "$(printf '%s\n' "quiet cma=256M $PARAMETERS" '' ' drm.edid_firmware=DP-1:edid/mine.bin video=HDMI-A-1:D')"
check "keeps the raspi-extra-cmdline over several lines" test "$(cat "$ROOT/etc/default/raspi-extra-cmdline.before-edid")" = "$(printf '%s\n' 'quiet  cma=256M' '' ' drm.edid_firmware=DP-1:edid/mine.bin video=HDMI-A-1:D')"

raspi_firmware
printf '%s\n' '' 'quiet' > "$ROOT/etc/default/raspi-extra-cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a raspi-extra-cmdline whose first line is empty"
check "fills the empty first line with the parameters and leaves the next one" test "$(cat "$ROOT/etc/default/raspi-extra-cmdline")" = "$(printf '%s\n' "$PARAMETERS" 'quiet')"

raspi_firmware
printf 'quiet -- splash\n' > "$ROOT/etc/default/raspi-extra-cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a -- in raspi-extra-cmdline"
check "puts the parameters before the -- of raspi-extra-cmdline" test "$(cat "$ROOT/etc/default/raspi-extra-cmdline")" = "quiet $PARAMETERS -- splash"

raspi_firmware
printf 'quiet systemd.setenv=TAG=#1\n' > "$ROOT/etc/default/raspi-extra-cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a # inside an argument of raspi-extra-cmdline"
check "a # inside an argument makes no comment of the first line of raspi-extra-cmdline" test "$(cat "$ROOT/etc/default/raspi-extra-cmdline")" = "quiet systemd.setenv=TAG=#1 $PARAMETERS"

raspi_firmware
stub update-initramfs "printf 'root=/dev/mmcblk0p2\n$PARAMETERS\n' > \"$ROOT/boot/firmware/cmdline.txt\""
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when update-initramfs puts the parameters on a second line of cmdline.txt, which the firmware does not read"
contains "$ERRORS" "Add them by hand to the first line of $ROOT/boot/firmware/cmdline.txt: $PARAMETERS" "asks for the parameters on the first line of cmdline.txt"

raspi_firmware
stub update-initramfs "printf 'root=/dev/mmcblk0p2 $PARAMETERS\n# a comment\n' > \"$ROOT/boot/firmware/cmdline.txt\""
run_script "$SCRIPT" "$EDID"
status_is 0 "takes cmdline.txt whose first line holds the parameters, whatever lines follow it"

raspi_firmware
stub update-initramfs "echo 'root=/dev/mmcblk0p2 -- $PARAMETERS' > \"$ROOT/boot/firmware/cmdline.txt\""
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when update-initramfs puts the parameters after a -- in cmdline.txt, which hands them to init"

raspi_firmware
stub update-initramfs "echo '-- $PARAMETERS' > \"$ROOT/boot/firmware/cmdline.txt\""
run_script "$SCRIPT" "$EDID"
status_is 1 "a -- at the start of cmdline.txt is a word too"

raspi_firmware
stub update-initramfs
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when update-initramfs leaves the parameters out of cmdline.txt"
contains "$ERRORS" "update-initramfs did not put the kernel parameters of $ROOT/etc/default/raspi-extra-cmdline in $ROOT/boot/firmware/cmdline.txt, on its first line." "says cmdline.txt lacks them"
contains "$ERRORS" "Add them by hand to the first line of $ROOT/boot/firmware/cmdline.txt: $PARAMETERS" "gives the parameters to add"

# The parameters to add by hand keep the user's entries of the first lines, the ones read, of
# raspi-extra-cmdline and cmdline.txt
raspi_firmware
printf '%s\n' 'quiet drm.edid_firmware=DP-2:edid/a.bin' '# drm.edid_firmware=DP-8:edid/old.bin' > "$ROOT/etc/default/raspi-extra-cmdline"
stub update-initramfs "printf 'root=/dev/mmcblk0p2 drm.edid_firmware=DP-3:edid/c.bin\n# drm.edid_firmware=DP-9:edid/d.bin\n' > \"$ROOT/boot/firmware/cmdline.txt\""
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when update-initramfs leaves the parameters out of cmdline.txt, next to user's entries"
contains "$ERRORS" "Add them by hand to the first line of $ROOT/boot/firmware/cmdline.txt: $FIRMWARE,DP-2:edid/a.bin,DP-3:edid/c.bin $VIDEO" "gives the parameters with the user's entries of both first lines"

raspi_firmware
stub update-initramfs "echo 'root=/dev/mmcblk0p2 $PARAMETERS drm.edid_firmware=DP-2:edid/a.bin' > \"$ROOT/boot/firmware/cmdline.txt\""
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when update-initramfs puts a drm.edid_firmware= after ours in cmdline.txt, which the kernel keeps in place of ours"

raspi_firmware
stub update-initramfs "echo 'root=/dev/mmcblk0p2 drm.edid_firmware=DP-2:edid/a.bin $PARAMETERS' > \"$ROOT/boot/firmware/cmdline.txt\""
run_script "$SCRIPT" "$EDID"
status_is 0 "takes cmdline.txt with a drm.edid_firmware= before ours"

raspi_firmware
stub update-initramfs "echo 'root=/dev/mmcblk0p2 $FIRMWARE,DP-1:edid/a.bin $VIDEO' > \"$ROOT/boot/firmware/cmdline.txt\""
run_script "$SCRIPT" "$EDID"
status_is 0 "takes our entry before the entries of others in cmdline.txt"

raspi_firmware
stub update-initramfs "echo 'root=/dev/mmcblk0p2 drm.edid_firmware=HDMI-A-10:edid/a.bin,HDMI-A-11:edid/b.bin,HDMI-A-1:edid/virtual-monitor.bin,DP-1:edid/c.bin $VIDEO' > \"$ROOT/boot/firmware/cmdline.txt\""
run_script "$SCRIPT" "$EDID"
status_is 0 "takes entries of longer names of ours before ours in cmdline.txt"

# The kernel takes the first entry whose name starts the output's name
raspi_firmware
stub update-initramfs "echo 'root=/dev/mmcblk0p2 drm.edid_firmware=HDMI-A:edid/a.bin,HDMI-A-1:edid/virtual-monitor.bin $VIDEO' > \"$ROOT/boot/firmware/cmdline.txt\""
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when update-initramfs puts an entry of others before ours in cmdline.txt"

raspi_firmware
stub update-initramfs "echo 'root=/dev/mmcblk0p2 $FIRMWARE' > \"$ROOT/boot/firmware/cmdline.txt\""
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when update-initramfs leaves video= out of cmdline.txt"

raspi_firmware
stub update-initramfs "echo 'root=/dev/mmcblk0p2 $VIDEO' > \"$ROOT/boot/firmware/cmdline.txt\""
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when update-initramfs leaves drm.edid_firmware= out of cmdline.txt"

raspi_firmware
rm "$STUBS/update-initramfs" "$STUBS/lsinitramfs"
run_script "$SCRIPT" "$EDID"
status_is 0 "with the hook of raspi-firmware but no update-initramfs, installs in cmdline.txt"
check "with no initrd for the hook to write cmdline.txt from, edits cmdline.txt itself" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "console=tty0 root=/dev/mmcblk0p2 rw rootwait $PARAMETERS"
check "writes no raspi-extra-cmdline without update-initramfs" test ! -e "$ROOT/etc/default/raspi-extra-cmdline"

# Raspberry Pi OS ships z50-raspi-firmware hooks at the same places, which only copy the initrd to
# /boot/firmware and read no raspi-extra-cmdline (RPi-Distro/firmware, pios/bookworm and
# pios/trixie): cmdline.txt is the user's, edited in place
raspberry_os_firmware() {
    raspberry boot/firmware/cmdline.txt "console=serial0,115200 console=tty1 root=PARTUUID=abc-02 rootfstype=ext4 fsck.repair=yes rootwait"
    mkdir -p "$ROOT/etc/initramfs/post-update.d" "$ROOT/etc/kernel/postinst.d"
    printf '#!/bin/sh\nfirmware_dst="/boot/firmware"\ncp -v "$initrd_path" "$firmware_dst/initramfs8"\n' > "$ROOT/etc/initramfs/post-update.d/z50-raspi-firmware"
    printf '#!/bin/sh\n/etc/initramfs/post-update.d/z50-raspi-firmware "$kernel_version" "$initrd_path"\n' > "$ROOT/etc/kernel/postinst.d/z50-raspi-firmware"
}

raspberry_os_firmware
run_script "$SCRIPT" "$EDID"
status_is 0 "installs on Raspberry Pi OS, whose raspi-firmware hooks only copy the initrd"
check "with Raspberry Pi OS's hooks, sets cmdline.txt itself" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "console=serial0,115200 console=tty1 root=PARTUUID=abc-02 rootfstype=ext4 fsck.repair=yes rootwait $PARAMETERS"
check "with Raspberry Pi OS's hooks, keeps the original cmdline.txt" test "$(cat "$ROOT/boot/firmware/cmdline.txt.before-edid")" = "console=serial0,115200 console=tty1 root=PARTUUID=abc-02 rootfstype=ext4 fsck.repair=yes rootwait"
check "with Raspberry Pi OS's hooks, writes no raspi-extra-cmdline" test ! -e "$ROOT/etc/default/raspi-extra-cmdline"
check "with Raspberry Pi OS's hooks, runs update-initramfs only for the EDID" test "$(grep -c '^update-initramfs' "$CALLS")" = 1

# Each of the two hooks of Debian's raspi-firmware alone writes no cmdline.txt at update-initramfs:
# the one of initramfs-tools, which update-initramfs runs, with the one of the kernel, which reads
# raspi-extra-cmdline
raspberry_os_firmware
rm "$ROOT/etc/kernel/postinst.d/z50-raspi-firmware"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a z50-raspi-firmware hook of initramfs-tools and none of the kernel"
check "with no hook of the kernel, sets cmdline.txt itself" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "console=serial0,115200 console=tty1 root=PARTUUID=abc-02 rootfstype=ext4 fsck.repair=yes rootwait $PARAMETERS"
check "the hook of the kernel that is not there prints no error" test ! -s "$ERRORS"

raspi_firmware
rm "$ROOT/etc/initramfs/post-update.d/z50-raspi-firmware"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with Debian's hook of the kernel and no hook of initramfs-tools for update-initramfs to run"
check "with no hook for update-initramfs to run, sets cmdline.txt itself" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "console=tty0 root=/dev/mmcblk0p2 rw rootwait $PARAMETERS"
check "with no hook for update-initramfs to run, writes no raspi-extra-cmdline" test ! -e "$ROOT/etc/default/raspi-extra-cmdline"

echo "# U-Boot"
no_boot_image
mkdir -p "$ROOT/etc/default"
printf '# U_BOOT_PARAMETERS="ro quiet"\nU_BOOT_PARAMETERS="ro quiet video=HDMI-A-1:D"\n' > "$ROOT/etc/default/u-boot"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with u-boot-menu"
check "sets U_BOOT_PARAMETERS" grep -qx "U_BOOT_PARAMETERS=\"ro quiet $PARAMETERS\"" "$ROOT/etc/default/u-boot"
check "leaves the comment alone" grep -qx '# U_BOOT_PARAMETERS="ro quiet"' "$ROOT/etc/default/u-boot"
check "keeps the original u-boot defaults" grep -qx 'U_BOOT_PARAMETERS="ro quiet video=HDMI-A-1:D"' "$ROOT/etc/default/u-boot.before-edid"
called "u-boot-update"

no_boot_image
mkdir -p "$ROOT/etc/default" "$ROOT/boot/extlinux"
printf '%s\n' 'U_BOOT_MENU_LABEL="Debian"' '#U_BOOT_PARAMETERS="quiet"' > "$ROOT/etc/default/u-boot"
echo "  append root=/dev/sda1" > "$ROOT/boot/extlinux/extlinux.conf"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with u-boot-menu and no U_BOOT_PARAMETERS"
check "starts from the u-boot-update default, leaving the comment alone" test "$(cat "$ROOT/etc/default/u-boot")" = "$(printf '%s\n' 'U_BOOT_MENU_LABEL="Debian"' '#U_BOOT_PARAMETERS="quiet"' '[ -n "$U_BOOT_PARAMETERS" ] || U_BOOT_PARAMETERS="ro quiet"' "U_BOOT_PARAMETERS=\"\$U_BOOT_PARAMETERS $PARAMETERS\"")"
check "u-boot-update, not the script, writes extlinux.conf" test "$(cat "$ROOT/boot/extlinux/extlinux.conf")" = "$(printf '%s\n' 'label linux' "  append root=/dev/mmcblk0p2 ro quiet $PARAMETERS")"

# sh still gives U_BOOT_PARAMETERS the value of a line that sets it on a condition; when that one
# sets nothing, the u-boot-update default stays (CONDITION:WHAT EXTLINUX.CONF GETS:whether the line
# that sets the default comes, with or without: it does only for a value that sh leaves empty)
for condition_case in '&&:ro quiet:with' '||:quiet nomodeset:without'; do
    condition="${condition_case%%:*}"
    extlinux_value="${condition_case#*:}"
    extlinux_value="${extlinux_value%:*}"
    expected_lines=("[ -e /nonexistent ] $condition U_BOOT_PARAMETERS=\"quiet nomodeset\"")
    [[ "${condition_case##*:}" == without ]] || expected_lines+=('[ -n "$U_BOOT_PARAMETERS" ] || U_BOOT_PARAMETERS="ro quiet"')
    expected_lines+=("U_BOOT_PARAMETERS=\"\$U_BOOT_PARAMETERS $PARAMETERS\"")
    no_boot_image
    mkdir -p "$ROOT/etc/default"
    printf '%s\n' "[ -e /nonexistent ] $condition U_BOOT_PARAMETERS=\"quiet nomodeset\"" > "$ROOT/etc/default/u-boot"
    stub u-boot-update "$UBOOT_UPDATE"
    run_script "$SCRIPT" "$EDID"
    status_is 0 "installs with U_BOOT_PARAMETERS set on a condition ($condition)"
    check "adds the parameters to what sh has, after the default for a value it leaves empty ($condition)" test "$(cat "$ROOT/etc/default/u-boot")" = "$(printf '%s\n' "${expected_lines[@]}")"
    check "extlinux.conf gets $extlinux_value and the parameters" grep -qx "  append root=/dev/mmcblk0p2 $extlinux_value $PARAMETERS" "$ROOT/boot/extlinux/extlinux.conf"
    cp "$ROOT/etc/default/u-boot" "$CASE/u-boot.first-run"
    run_script "$SCRIPT" "$EDID"
    status_is 0 "installs again with U_BOOT_PARAMETERS set on a condition ($condition)"
    check "a second run leaves /etc/default/u-boot as the first one did ($condition)" cmp "$CASE/u-boot.first-run" "$ROOT/etc/default/u-boot"
done

run_script "$SCRIPT" "$EDID" DP-1
status_is 0 "installs on another output with U_BOOT_PARAMETERS set on a condition"
check "the line it added gets the parameters of the other output in place of ours" test "$(tail -n 1 "$ROOT/etc/default/u-boot")" = 'U_BOOT_PARAMETERS="$U_BOOT_PARAMETERS drm.edid_firmware=DP-1:edid/virtual-monitor.bin video=DP-1:e"'
check "extlinux.conf gets the value of the condition and the parameters of the other output" grep -qx "  append root=/dev/mmcblk0p2 quiet nomodeset drm.edid_firmware=DP-1:edid/virtual-monitor.bin video=DP-1:e" "$ROOT/boot/extlinux/extlinux.conf"

# The kernel keeps only the last drm.edid_firmware=: a user's entry on a line that sets the value on
# a condition, which stays as it is, goes into ours too
no_boot_image
mkdir -p "$ROOT/etc/default"
printf '%s\n' '[ -e /nonexistent ] || U_BOOT_PARAMETERS="ro quiet drm.edid_firmware=DP-2:edid/a.bin"' > "$ROOT/etc/default/u-boot"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a user's entry in U_BOOT_PARAMETERS set on a condition"
check "the line it adds holds the user's entry in ours" test "$(tail -n 1 "$ROOT/etc/default/u-boot")" = "U_BOOT_PARAMETERS=\"\$U_BOOT_PARAMETERS $FIRMWARE,DP-2:edid/a.bin $VIDEO\""
check "the last drm.edid_firmware= of extlinux.conf, the one the kernel keeps, holds the user's entry" grep -qx "  append root=/dev/mmcblk0p2 ro quiet drm.edid_firmware=DP-2:edid/a.bin $FIRMWARE,DP-2:edid/a.bin $VIDEO" "$ROOT/boot/extlinux/extlinux.conf"
cp "$ROOT/etc/default/u-boot" "$CASE/u-boot.first-run"
run_script "$SCRIPT" "$EDID"
check "a second run keeps the user's entry once" cmp "$CASE/u-boot.first-run" "$ROOT/etc/default/u-boot"

# The entry of a line that a later one sets again stays out of ours: the user switched it off. The
# entry of a line that the last one adds to goes into ours
no_boot_image
mkdir -p "$ROOT/etc/default"
printf '%s\n' 'U_BOOT_PARAMETERS="ro quiet drm.edid_firmware=DP-2:edid/old.bin"' 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with u-boot-menu after a line that a later one sets again"
check "the last U_BOOT_PARAMETERS line gets the parameters without the entry of the line set again" test "$(cat "$ROOT/etc/default/u-boot")" = "$(printf '%s\n' 'U_BOOT_PARAMETERS="ro quiet"' "U_BOOT_PARAMETERS=\"ro quiet $PARAMETERS\"")"
check "extlinux.conf gets the parameters without the entry of the line set again" grep -qx "  append root=/dev/mmcblk0p2 ro quiet $PARAMETERS" "$ROOT/boot/extlinux/extlinux.conf"

no_boot_image
mkdir -p "$ROOT/etc/default"
printf '%s\n' 'U_BOOT_PARAMETERS="ro quiet drm.edid_firmware=DP-2:edid/a.bin"' 'U_BOOT_PARAMETERS="$U_BOOT_PARAMETERS splash"' > "$ROOT/etc/default/u-boot"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with u-boot-menu after a line that the last one adds to"
check "the last U_BOOT_PARAMETERS line gets the parameters with the entry of the line it adds to" test "$(cat "$ROOT/etc/default/u-boot")" = "$(printf '%s\n' 'U_BOOT_PARAMETERS="ro quiet"' "U_BOOT_PARAMETERS=\"\$U_BOOT_PARAMETERS splash $FIRMWARE,DP-2:edid/a.bin $VIDEO\"")"
check "extlinux.conf gets the parameters with the entry of the line the last one adds to" grep -qx "  append root=/dev/mmcblk0p2 ro quiet splash $FIRMWARE,DP-2:edid/a.bin $VIDEO" "$ROOT/boot/extlinux/extlinux.conf"

# Nor is that entry in the parameters to add by hand
no_boot_image
mkdir -p "$ROOT/etc/default"
printf '%s\n' 'U_BOOT_PARAMETERS="ro quiet drm.edid_firmware=DP-2:edid/old.bin"' 'U_BOOT_PARAMETERS="$(echo ro quiet)"' > "$ROOT/etc/default/u-boot"
cp "$ROOT/etc/default/u-boot" "$CASE/u-boot.before"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a U_BOOT_PARAMETERS value with a command after a line it sets again"
contains "$ERRORS" "Add them by hand: $PARAMETERS" "the parameters to add by hand leave out the entry of the U_BOOT_PARAMETERS line set again"
check "leaves /etc/default/u-boot as it was with a command after a line it sets again" cmp "$CASE/u-boot.before" "$ROOT/etc/default/u-boot"
not_called u-boot-update

no_boot_image
mkdir -p "$ROOT/etc/default"
echo 'U_BOOT_PARAMETERS="ro quiet -- splash"' > "$ROOT/etc/default/u-boot"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a -- in U_BOOT_PARAMETERS"
check "puts the parameters before the -- of U_BOOT_PARAMETERS" grep -qx "U_BOOT_PARAMETERS=\"ro quiet $PARAMETERS -- splash\"" "$ROOT/etc/default/u-boot"

# The last line counts, and when it adds to an earlier one, a -- there comes before the parameters,
# also when the last line has a -- of its own after them
no_boot_image
mkdir -p "$ROOT/etc/default"
printf '%s\n' 'U_BOOT_PARAMETERS="ro quiet -- single"' 'U_BOOT_PARAMETERS="$U_BOOT_PARAMETERS splash -- more"' > "$ROOT/etc/default/u-boot"
cp "$ROOT/etc/default/u-boot" "$CASE/u-boot.before"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when U_BOOT_PARAMETERS adds to a value with a --, which would hand the parameters to init"
contains "$ERRORS" "The kernel parameters would come after a -- word in the value of U_BOOT_PARAMETERS in $ROOT/etc/default/u-boot: the kernel hands the words after it to init." "names the -- of the earlier line"
contains "$ERRORS" "Add them by hand before the --: $PARAMETERS" "gives the parameters to add before the --"
not_contains "$ERRORS" "spans lines" "does not blame a value it cannot read for the --"
check "leaves /etc/default/u-boot as it was on a --" cmp "$CASE/u-boot.before" "$ROOT/etc/default/u-boot"
not_called u-boot-update

no_boot_image
mkdir -p "$ROOT/etc/default"
echo 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
stub u-boot-update "mkdir -p \"$ROOT/boot/extlinux\"; echo '  append root=/dev/mmcblk0p2 -- $PARAMETERS' > \"$ROOT/boot/extlinux/extlinux.conf\""
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when u-boot-update puts the parameters after a -- in extlinux.conf, which hands them to init"

# u-boot-update takes "ro quiet" for an empty U_BOOT_PARAMETERS as for a missing one
for value in '""' "''" ''; do
    no_boot_image
    mkdir -p "$ROOT/etc/default"
    printf '%s\n' "U_BOOT_PARAMETERS=$value" > "$ROOT/etc/default/u-boot"
    stub u-boot-update "$UBOOT_UPDATE"
    run_script "$SCRIPT" "$EDID"
    status_is 0 "installs with u-boot-menu and U_BOOT_PARAMETERS=$value"
    check "an empty U_BOOT_PARAMETERS=$value starts from the u-boot-update default" grep -q "^U_BOOT_PARAMETERS=[\"']ro quiet $PARAMETERS[\"']\$" "$ROOT/etc/default/u-boot"
    check "extlinux.conf keeps ro quiet with U_BOOT_PARAMETERS=$value" grep -qx "  append root=/dev/mmcblk0p2 ro quiet $PARAMETERS" "$ROOT/boot/extlinux/extlinux.conf"
done

# u-boot-update takes "ro quiet" only when U_BOOT_PARAMETERS is still empty after the conf.d
# fragments, which it reads after /etc/default/u-boot: a fragment that adds to the value
# (U_BOOT_PARAMETERS="$U_BOOT_PARAMETERS console=...") makes it not empty, and the default does not
# come in (FOLDER OF THE FRAGMENT:LINE OF /etc/default/u-boot)
for fragment_case in 'usr/share/u-boot-menu/conf.d:' 'etc/u-boot-menu/conf.d:U_BOOT_PARAMETERS=""'; do
    fragment_folder="${fragment_case%%:*}"
    no_boot_image
    mkdir -p "$ROOT/etc/default" "$ROOT/$fragment_folder"
    printf '%s\n' 'U_BOOT_TIMEOUT=50' "${fragment_case#*:}" > "$ROOT/etc/default/u-boot"
    printf '%s\n' 'U_BOOT_PARAMETERS="$U_BOOT_PARAMETERS console=ttyS2,1500000"' > "$ROOT/$fragment_folder/board.conf"
    stub u-boot-update "$UBOOT_UPDATE"
    run_script "$SCRIPT" "$EDID"
    status_is 0 "installs with a fragment in $fragment_folder that adds to U_BOOT_PARAMETERS (${fragment_case#*:})"
    not_contains "$ROOT/etc/default/u-boot" "ro quiet" "with a fragment in $fragment_folder that adds to the value, /etc/default/u-boot gets no default (${fragment_case#*:})"
    check "with a fragment in $fragment_folder that adds to the value, extlinux.conf gets the parameters and the fragment's, and no ro quiet (${fragment_case#*:})" test "$(awk '/append/ { $1 = $1; print }' "$ROOT/boot/extlinux/extlinux.conf")" = "append root=/dev/mmcblk0p2 $PARAMETERS console=ttyS2,1500000"
done

check "an empty U_BOOT_PARAMETERS that a fragment adds to gets the parameters alone" test "$(cat "$ROOT/etc/default/u-boot")" = "$(printf '%s\n' 'U_BOOT_TIMEOUT=50' "U_BOOT_PARAMETERS=\"$PARAMETERS\"")"

# A fragment that leaves U_BOOT_PARAMETERS empty keeps the default
no_boot_image
mkdir -p "$ROOT/etc/default" "$ROOT/etc/u-boot-menu/conf.d"
printf '%s\n' 'U_BOOT_PARAMETERS=""' > "$ROOT/etc/default/u-boot"
printf '%s\n' 'U_BOOT_TIMEOUT=10' > "$ROOT/etc/u-boot-menu/conf.d/timeout.conf"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a fragment that leaves U_BOOT_PARAMETERS empty"
check "with a fragment that leaves the value empty, U_BOOT_PARAMETERS starts from the default" grep -qx "U_BOOT_PARAMETERS=\"ro quiet $PARAMETERS\"" "$ROOT/etc/default/u-boot"
check "with a fragment that leaves the value empty, extlinux.conf keeps ro quiet" grep -qx "  append root=/dev/mmcblk0p2 ro quiet $PARAMETERS" "$ROOT/boot/extlinux/extlinux.conf"

# Blanks are not empty for u-boot-update (${U_BOOT_PARAMETERS:-ro quiet}): they get no default
no_boot_image
mkdir -p "$ROOT/etc/default"
printf '%s\n' 'U_BOOT_PARAMETERS="  "' > "$ROOT/etc/default/u-boot"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a U_BOOT_PARAMETERS of blanks"
check "a U_BOOT_PARAMETERS of blanks gets no default" grep -qx "U_BOOT_PARAMETERS=\"$PARAMETERS\"" "$ROOT/etc/default/u-boot"
check "extlinux.conf gets no ro quiet that was not there" grep -qx "  append root=/dev/mmcblk0p2 $PARAMETERS" "$ROOT/boot/extlinux/extlinux.conf"

no_boot_image
mkdir -p "$ROOT/etc/default"
printf '%s\n' 'U_BOOT_PARAMETERS=""' 'U_BOOT_PARAMETERS="$U_BOOT_PARAMETERS console=ttyS2"' > "$ROOT/etc/default/u-boot"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with an empty U_BOOT_PARAMETERS that a later line adds to"
check "only the last line, which is not empty, gets the parameters, with no default" test "$(cat "$ROOT/etc/default/u-boot")" = "$(printf '%s\n' 'U_BOOT_PARAMETERS=""' "U_BOOT_PARAMETERS=\"\$U_BOOT_PARAMETERS console=ttyS2 $PARAMETERS\"")"

no_boot_image
mkdir -p "$ROOT/etc/default"
printf '%s\n' 'U_BOOT_PARAMETERS="drm.edid_firmware=DP-2:edid/a.bin"' > "$ROOT/etc/default/u-boot"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a U_BOOT_PARAMETERS of only a user's drm.edid_firmware="
check "a U_BOOT_PARAMETERS that was not empty gets no default" grep -qx "U_BOOT_PARAMETERS=\"$FIRMWARE,DP-2:edid/a.bin $VIDEO\"" "$ROOT/etc/default/u-boot"

# Debian 13's u-boot-menu, with U_BOOT_PARAMETERS unset, takes them from /etc/kernel/cmdline
no_boot_image
mkdir -p "$ROOT/etc/default" "$ROOT/etc/kernel"
printf '%s\n' '#U_BOOT_PARAMETERS="ro quiet"' 'U_BOOT_TIMEOUT="10"' > "$ROOT/etc/default/u-boot"
echo "root=/dev/mmcblk0p2 console=ttyS2,1500000 rootwait cma=256M" > "$ROOT/etc/kernel/cmdline"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with u-boot-menu reading /etc/kernel/cmdline"
check "adds the parameters to /etc/kernel/cmdline" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=/dev/mmcblk0p2 console=ttyS2,1500000 rootwait cma=256M $PARAMETERS"
check "leaves /etc/default/u-boot alone" test ! -e "$ROOT/etc/default/u-boot.before-edid"
check "u-boot-update keeps the console and the other parameters" grep -qx "  append root=/dev/mmcblk0p2 console=ttyS2,1500000 rootwait cma=256M $PARAMETERS" "$ROOT/boot/extlinux/extlinux.conf"

no_boot_image
mkdir -p "$ROOT/etc/default" "$ROOT/etc/kernel" "$ROOT/usr/share/u-boot-menu/conf.d"
echo 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
echo 'U_BOOT_PARAMETERS=""' > "$ROOT/usr/share/u-boot-menu/conf.d/10-board.conf"
echo "root=/dev/mmcblk0p2 console=ttyS2,1500000" > "$ROOT/etc/kernel/cmdline"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a fragment that empties U_BOOT_PARAMETERS"
check "with U_BOOT_PARAMETERS emptied by a fragment, sets /etc/kernel/cmdline" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=/dev/mmcblk0p2 console=ttyS2,1500000 $PARAMETERS"

no_boot_image
mkdir -p "$ROOT/etc/default" "$ROOT/etc/kernel"
echo 'U_BOOT_PARAMETERS="console=ttyS2,1500000"' > "$ROOT/etc/default/u-boot"
echo "root=/dev/mmcblk0p2 other" > "$ROOT/etc/kernel/cmdline"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with U_BOOT_PARAMETERS set and /etc/kernel/cmdline there"
check "with U_BOOT_PARAMETERS set, sets it, not /etc/kernel/cmdline" grep -qx "U_BOOT_PARAMETERS=\"console=ttyS2,1500000 $PARAMETERS\"" "$ROOT/etc/default/u-boot"
check "leaves /etc/kernel/cmdline alone when U_BOOT_PARAMETERS is set" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=/dev/mmcblk0p2 other"

no_boot_image
mkdir -p "$ROOT/etc/default" "$ROOT/etc/kernel" "$ROOT/etc/u-boot-menu/conf.d/folder.conf"
echo 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
echo "root=/dev/mmcblk0p2 console=ttyS2,1500000" > "$ROOT/etc/kernel/cmdline"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a folder among the u-boot-menu fragments"
check "a folder is no fragment: U_BOOT_PARAMETERS stays the one set" grep -qx "U_BOOT_PARAMETERS=\"ro quiet $PARAMETERS\"" "$ROOT/etc/default/u-boot"

no_boot_image
mkdir -p "$ROOT/etc/default" "$ROOT/etc/u-boot-menu/conf.d"
echo 'U_BOOT_PARAMETERS="ro quiet drm.edid_firmware=DP-2:edid/a.bin"' > "$ROOT/etc/default/u-boot"
echo 'U_BOOT_PARAMETERS="drm.edid_firmware=DP-3:edid/c.bin console=ttyS2,1500000 rootwait"' > "$ROOT/etc/u-boot-menu/conf.d/50-board.conf"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when a u-boot-menu fragment sets U_BOOT_PARAMETERS again"
contains "$ERRORS" "u-boot-update did not put the kernel parameters in $ROOT/boot/extlinux/extlinux.conf, ours as the last drm.edid_firmware= and the last video=HDMI-A-1: word: a fragment in /etc/u-boot-menu/conf.d or /usr/share/u-boot-menu/conf.d may set U_BOOT_PARAMETERS again, or add a drm.edid_firmware= or a video=HDMI-A-1: after ours." "says the parameters did not get to extlinux.conf"
contains "$ERRORS" "Add them by hand where U_BOOT_PARAMETERS is set last, then run u-boot-update: $FIRMWARE,DP-2:edid/a.bin,DP-3:edid/c.bin $VIDEO" "gives the parameters to add by hand, with the user's entries of /etc/default/u-boot and the fragment"
not_contains "$OUTPUT" "Done" "does not say Done"

# The kernel keeps only the last drm.edid_firmware=: a fragment that adds one drops ours
no_boot_image
mkdir -p "$ROOT/etc/default" "$ROOT/etc/u-boot-menu/conf.d"
echo 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
echo 'U_BOOT_PARAMETERS="$U_BOOT_PARAMETERS drm.edid_firmware=DP-2:edid/a.bin"' > "$ROOT/etc/u-boot-menu/conf.d/50-board.conf"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when a u-boot-menu fragment adds a drm.edid_firmware= after ours"
check "u-boot-update put the fragment's drm.edid_firmware= after ours" grep -qx "  append root=/dev/mmcblk0p2 ro quiet $PARAMETERS drm.edid_firmware=DP-2:edid/a.bin" "$ROOT/boot/extlinux/extlinux.conf"
contains "$ERRORS" "Add them by hand where U_BOOT_PARAMETERS is set last, then run u-boot-update: $FIRMWARE,DP-2:edid/a.bin $VIDEO" "gives the parameters with the entry of the fragment"

# The kernel keeps the last video= of an output: a fragment that adds one for ours drops ours
no_boot_image
mkdir -p "$ROOT/etc/default" "$ROOT/etc/u-boot-menu/conf.d"
echo 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
echo 'U_BOOT_PARAMETERS="$U_BOOT_PARAMETERS video=HDMI-A-1:d"' > "$ROOT/etc/u-boot-menu/conf.d/50-board.conf"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when a u-boot-menu fragment adds a video= of the output after ours"
check "u-boot-update put the fragment's video= after ours" grep -qx "  append root=/dev/mmcblk0p2 ro quiet $PARAMETERS video=HDMI-A-1:d" "$ROOT/boot/extlinux/extlinux.conf"
contains "$ERRORS" "Add them by hand where U_BOOT_PARAMETERS is set last, then run u-boot-update: $PARAMETERS" "gives the parameters for the fragment's video="
not_contains "$OUTPUT" "Done" "does not say Done after a later video= of the output"

# A fragment can put a video= of the output before ours, which does no harm
no_boot_image
mkdir -p "$ROOT/etc/default" "$ROOT/etc/u-boot-menu/conf.d"
echo 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
echo 'U_BOOT_PARAMETERS="video=HDMI-A-1:1024x768 $U_BOOT_PARAMETERS"' > "$ROOT/etc/u-boot-menu/conf.d/50-board.conf"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs when a u-boot-menu fragment puts a video= of the output before ours"
check "extlinux.conf gets the fragment's video= before ours" grep -qx "  append root=/dev/mmcblk0p2 video=HDMI-A-1:1024x768 ro quiet $PARAMETERS" "$ROOT/boot/extlinux/extlinux.conf"
contains "$OUTPUT" "Done" "says Done with a video= of the output before ours"

# u-boot-update before version 4 does not read /etc/kernel/cmdline; its comments are no arguments
no_boot_image
mkdir -p "$ROOT/etc/default" "$ROOT/etc/kernel"
printf '%s\n' '#U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
printf '%s\n' '# drm.edid_firmware=DP-9:edid/d.bin' 'root=/dev/mmcblk0p2 drm.edid_firmware=DP-2:edid/a.bin' > "$ROOT/etc/kernel/cmdline"
stub u-boot-update "mkdir -p \"\$ROOT/boot/extlinux\"; echo '  append root=/dev/mmcblk0p2 ro quiet' > \"\$ROOT/boot/extlinux/extlinux.conf\""
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when u-boot-update leaves out the parameters of /etc/kernel/cmdline"
contains "$ERRORS" "Add them by hand where U_BOOT_PARAMETERS is set last, then run u-boot-update: $FIRMWARE,DP-2:edid/a.bin $VIDEO" "gives the parameters with the user's entry of /etc/kernel/cmdline, not of its comment"

# With U_BOOT_PARAMETERS emptied by a fragment, u-boot-update reads /etc/kernel/cmdline and not the
# value of /etc/default/u-boot: the entries of others to add by hand are those of /etc/kernel/cmdline
no_boot_image
mkdir -p "$ROOT/etc/default" "$ROOT/etc/kernel" "$ROOT/etc/u-boot-menu/conf.d"
echo 'U_BOOT_PARAMETERS="ro quiet drm.edid_firmware=DP-3:edid/c.bin"' > "$ROOT/etc/default/u-boot"
echo 'U_BOOT_PARAMETERS=""' > "$ROOT/etc/u-boot-menu/conf.d/50-board.conf"
echo 'root=/dev/mmcblk0p2 systemd.setenv=TAG=#1 drm.edid_firmware=DP-2:edid/a.bin' > "$ROOT/etc/kernel/cmdline"
stub u-boot-update "mkdir -p \"\$ROOT/boot/extlinux\"; echo '  append root=/dev/mmcblk0p2 ro quiet' > \"\$ROOT/boot/extlinux/extlinux.conf\""
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when u-boot-update leaves out the parameters of /etc/kernel/cmdline, U_BOOT_PARAMETERS emptied"
contains "$ERRORS" "Add them by hand where U_BOOT_PARAMETERS is set last, then run u-boot-update: $FIRMWARE,DP-2:edid/a.bin $VIDEO" "gives the parameters with the entry of /etc/kernel/cmdline, # inside an argument too, not of /etc/default/u-boot"

no_boot_image
mkdir -p "$ROOT/etc/default"
echo 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
stub u-boot-update
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when u-boot-update writes no extlinux.conf"

no_boot_image
mkdir -p "$ROOT/etc/default"
echo 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
stub u-boot-update "mkdir -p \"\$ROOT/boot/extlinux\"; printf 'label a\\n  append root=/dev/a $PARAMETERS\\nlabel b\\n  append root=/dev/b\\n' > \"\$ROOT/boot/extlinux/extlinux.conf\""
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when an append line of extlinux.conf lacks the parameters"
check "the label with the parameters is no proof for the other" grep -qx "  append root=/dev/a $PARAMETERS" "$ROOT/boot/extlinux/extlinux.conf"

for append in "$PARAMETERS drm.edid_firmware=DP-2:edid/a.bin" "drm.edid_firmware=DP-1:edid/a.bin,HDMI-A-1:edid/virtual-monitor.bin $VIDEO" "drm.edid_firmware=HDMI-A-10:edid/a.bin,HDMI-A-2:edid/b.bin,HDMI-A-1:edid/virtual-monitor.bin $VIDEO" "$FIRMWARE" "$VIDEO"; do
    no_boot_image
    mkdir -p "$ROOT/etc/default"
    echo 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
    stub u-boot-update "mkdir -p \"\$ROOT/boot/extlinux\"; echo '  append root=/dev/a $append' > \"\$ROOT/boot/extlinux/extlinux.conf\""
    run_script "$SCRIPT" "$EDID"
    status_is 1 "stops when the append line of extlinux.conf has $append"
done

no_boot_image
mkdir -p "$ROOT/etc/default"
echo 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
stub u-boot-update "mkdir -p \"\$ROOT/boot/extlinux\"; echo '  append root=/dev/a console=ttyS2,1500000 $FIRMWARE,DP-1:edid/a.bin $VIDEO' > \"\$ROOT/boot/extlinux/extlinux.conf\""
run_script "$SCRIPT" "$EDID"
status_is 0 "takes our entry before the entries of others in extlinux.conf"

no_boot_image
mkdir -p "$ROOT/etc/default"
echo 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
stub u-boot-update "mkdir -p \"\$ROOT/boot/extlinux\"; echo '  append root=/dev/a drm.edid_firmware=DP-2:edid/a.bin $PARAMETERS' > \"\$ROOT/boot/extlinux/extlinux.conf\""
run_script "$SCRIPT" "$EDID"
status_is 0 "takes a drm.edid_firmware= before ours in extlinux.conf"

no_boot_image
mkdir -p "$ROOT/etc/default"
echo 'U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
stub u-boot-update "mkdir -p \"\$ROOT/boot/extlinux\"; echo '  append root=/dev/a drm.edid_firmware=HDMI-A-10:edid/a.bin,HDMI-A-1:edid/virtual-monitor.bin $VIDEO' > \"\$ROOT/boot/extlinux/extlinux.conf\""
run_script "$SCRIPT" "$EDID"
status_is 0 "takes an entry of a longer name of ours before ours in extlinux.conf"

no_boot_image
mkdir -p "$ROOT/etc/default"
echo "U_BOOT_PARAMETERS='ro quiet video=HDMI-A-1:D'" > "$ROOT/etc/default/u-boot"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with U_BOOT_PARAMETERS in single quotes"
check "rewrites U_BOOT_PARAMETERS inside the single quotes" grep -qx "U_BOOT_PARAMETERS='ro quiet $PARAMETERS'" "$ROOT/etc/default/u-boot"

no_boot_image
mkdir -p "$ROOT/etc/default"
printf '%s\n' '#U_BOOT_PARAMETERS="quiet"' '  export U_BOOT_PARAMETERS="ro quiet"' > "$ROOT/etc/default/u-boot"
stub u-boot-update "$UBOOT_UPDATE"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with an indented, exported U_BOOT_PARAMETERS"
check "rewrites the exported U_BOOT_PARAMETERS in place" test "$(cat "$ROOT/etc/default/u-boot")" = "$(printf '%s\n' '#U_BOOT_PARAMETERS="quiet"' "  export U_BOOT_PARAMETERS=\"ro quiet $PARAMETERS\"")"
contains "$OUTPUT" "  export U_BOOT_PARAMETERS=\"ro quiet $PARAMETERS\"" "shows the exported U_BOOT_PARAMETERS"
called "u-boot-update"
contains "$OUTPUT" "Done" "goes on to the end with an exported U_BOOT_PARAMETERS"

no_boot_image
mkdir -p "$ROOT/etc/default" "$ROOT/boot/extlinux"
echo 'U_BOOT_PARAMETERS="ro"' > "$ROOT/etc/default/u-boot"
echo "append root=/dev/sda1" > "$ROOT/boot/extlinux/extlinux.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "without u-boot-update, edits extlinux.conf"
check "leaves /etc/default/u-boot alone" grep -qx 'U_BOOT_PARAMETERS="ro"' "$ROOT/etc/default/u-boot"
check "changes extlinux.conf" grep -qx "append root=/dev/sda1 $PARAMETERS" "$ROOT/boot/extlinux/extlinux.conf"

no_boot_image
mkdir -p "$ROOT/boot/extlinux"
printf 'label linux\n  kernel /Image\n  APPEND root=/dev/mmcblk0p2 video=HDMI-A-1:D\n  #append root=/dev/sda1\nlabel rescue\n  append root=/dev/mmcblk0p2 single\n' > "$ROOT/boot/extlinux/extlinux.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with extlinux.conf"
check "changes every append line" test "$(grep -ci "append.*$PARAMETERS" "$ROOT/boot/extlinux/extlinux.conf")" = 2
check "leaves a commented append line alone" grep -qx "  #append root=/dev/sda1" "$ROOT/boot/extlinux/extlinux.conf"
check "keeps the case and indentation" grep -qx "  APPEND root=/dev/mmcblk0p2 $PARAMETERS" "$ROOT/boot/extlinux/extlinux.conf"
check "keeps the original extlinux.conf" grep -q 'video=HDMI-A-1:D' "$ROOT/boot/extlinux/extlinux.conf.before-edid"

no_boot_image
mkdir -p "$ROOT/boot/extlinux"
printf 'label linux\n  menu label Linux, append mode\n  append root=/dev/sda1\n' > "$ROOT/boot/extlinux/extlinux.conf"
run_script "$SCRIPT" "$EDID"
check "changes the append line, not a label that names append" test "$(cat "$ROOT/boot/extlinux/extlinux.conf")" = "$(printf '%s\n' 'label linux' '  menu label Linux, append mode' "  append root=/dev/sda1 $PARAMETERS")"

no_boot_image
mkdir -p "$ROOT/boot/extlinux"
printf 'label linux\n  kernel /Image\n' > "$ROOT/boot/extlinux/extlinux.conf"
run_script "$SCRIPT" "$EDID"
status_is 1 "fails with an extlinux.conf without append"
contains "$ERRORS" "has no append line" "says there is no append line"
check "keeps no backup of extlinux.conf" test ! -e "$ROOT/boot/extlinux/extlinux.conf.before-edid"

# Each label of extlinux.conf boots alone: its append line keeps only its own entries
no_boot_image
mkdir -p "$ROOT/boot/extlinux"
printf '%s\n' 'label a' '  append root=/dev/a drm.edid_firmware=DP-1:edid/a.bin video=HDMI-A-1:e' 'label b' '  append root=/dev/b drm.edid_firmware=DP-2:edid/b.bin' > "$ROOT/boot/extlinux/extlinux.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in extlinux.conf with entries of others in two labels"
check "each append line gets ours with its own entries" test "$(cat "$ROOT/boot/extlinux/extlinux.conf")" = "$(printf '%s\n' 'label a' "  append root=/dev/a $FIRMWARE,DP-1:edid/a.bin $VIDEO" 'label b' "  append root=/dev/b $FIRMWARE,DP-2:edid/b.bin $VIDEO")"

echo "# UKI"
uki
stub dracut
stub kernel-install
mkdir -p "$ROOT/usr/lib/kernel"
printf '#layout=uki\n' > "$ROOT/usr/lib/kernel/install.conf"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a UKI the machine did not build"
contains "$ERRORS" "boots a UKI that it did not build" "says why it stops"
contains "$ERRORS" "Nothing was changed." "says nothing was changed"
check "copies no EDID" test ! -e "$ROOT/lib/firmware"
check "writes no dracut hook" test ! -e "$ROOT/etc/dracut.conf.d"
not_called dracut
not_called kernel-install

uki
stub mkinitcpio
mkdir -p "$ROOT/etc/mkinitcpio.d"
printf 'PRESETS=(default)\n#default_uki="/efi/EFI/Linux/arch-linux.efi"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when the presets build no UKI"
not_called "mkinitcpio -P"

uki
stub mkinitcpio
mkdir -p "$ROOT/etc/mkinitcpio.d"
printf 'PRESETS=(default)\ndefault_uki="/efi/EFI/Linux/arch-linux.efi"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI that mkinitcpio builds"
check "writes the command line from the running one" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw quiet my.initrd=keep $PARAMETERS"
check "with no /etc/kernel/cmdline before, marks that the script wrote it" test -e "$ROOT/etc/kernel/cmdline.absent-before-edid"
check "keeps no copy of the file it wrote" test ! -e "$ROOT/etc/kernel/cmdline.before-edid"
contains "$ROOT/etc/mkinitcpio.conf.d/virtual-monitor.conf" "FILES+=(/lib/firmware/edid/virtual-monitor.bin)" "adds the EDID to the UKI initrd"
contains "$OUTPUT" "Building the UKI" "says it builds the UKI"
called "mkinitcpio -P"
not_contains "$OUTPUT" "Checking that the EDID is in the image" "does not look for an initramfs image"

uki
stub dracut
stub kernel-install
mkdir -p "$ROOT/etc/kernel"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
printf 'root=UUID=abc rw video=HDMI-A-1:D\n' > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI that kernel-install builds"
check "replaces the parameters in /etc/kernel/cmdline" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw $PARAMETERS"
contains "$ROOT/etc/dracut.conf.d/90-edid-virtual-monitor.conf" "virtual-monitor.bin" "adds the EDID to dracut"
called "kernel-install add $KERNEL_VERSION $ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"
not_called "dracut -f"

uki
stub kernel-install
mkdir -p "$ROOT/usr/lib/kernel"
printf 'layout=uki\n' > "$ROOT/usr/lib/kernel/install.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "reads layout=uki from /usr/lib/kernel/install.conf"
called "kernel-install add $KERNEL_VERSION $ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"

uki
stub kernel-install
mkdir -p "$ROOT/etc/kernel" "$ROOT/usr/lib/kernel"
printf 'layout=bls\n' > "$ROOT/etc/kernel/install.conf"
printf 'layout=uki\n' > "$ROOT/usr/lib/kernel/install.conf"
run_script "$SCRIPT" "$EDID"
status_is 1 "the /etc install.conf wins over the /usr/lib one"
not_called kernel-install

uki
stub kernel-install
mkdir -p "$ROOT/etc/kernel" "$ROOT/usr/lib/kernel"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
printf 'layout=bls\n' > "$ROOT/usr/lib/kernel/install.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "reads layout=uki from /etc/kernel/install.conf alone"
called "kernel-install add $KERNEL_VERSION $ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"

# kernel-install (systemd 255 and later) reads the first install.conf of /etc/kernel, /run/kernel,
# /usr/local/lib/kernel and /usr/lib/kernel, then the install.conf.d/*.conf files of them all in the
# order of their names, one of an earlier folder hiding the same name in later folders: the last
# layout= counts. kernel_install_layout_case FILE TEXT...: a UKI that kernel-install may build, each
# FILE (under ROOT) holding its TEXT as it is
kernel_install_layout_case() {
    uki
    stub kernel-install
    while [[ $# -gt 0 ]]; do
        mkdir -p "$(dirname "$ROOT/$1")"
        printf '%s' "$2" > "$ROOT/$1"
        shift 2
    done
}

kernel_install_layout_case etc/kernel/install.conf.d/50-uki.conf $'layout=uki\n'
run_script "$SCRIPT" "$EDID"
status_is 0 "reads layout=uki from an install.conf.d drop-in"
called "kernel-install add $KERNEL_VERSION $ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"

kernel_install_layout_case run/kernel/install.conf.d/50-uki.conf $'layout=uki\n'
run_script "$SCRIPT" "$EDID"
status_is 0 "reads layout=uki from a drop-in of /run/kernel"

kernel_install_layout_case etc/kernel/install.conf $'layout=uki\n' usr/lib/kernel/install.conf.d/50-bls.conf $'layout=bls\n'
run_script "$SCRIPT" "$EDID"
status_is 1 "a drop-in, read after install.conf, wins over it"
not_called kernel-install

kernel_install_layout_case etc/kernel/install.conf.d/20-uki.conf $'layout=uki\n' usr/lib/kernel/install.conf.d/10-bls.conf $'layout=bls\n'
run_script "$SCRIPT" "$EDID"
status_is 0 "reads the drop-ins in the order of their names, not of their folders"

kernel_install_layout_case etc/kernel/install.conf.d/50-layout.conf $'layout=uki\n' usr/lib/kernel/install.conf.d/50-layout.conf $'layout=bls\n'
run_script "$SCRIPT" "$EDID"
status_is 0 "a drop-in of /etc hides the one of the same name in /usr/lib"

kernel_install_layout_case usr/local/lib/kernel/install.conf.d/50-layout.conf $'layout=uki\n' usr/lib/kernel/install.conf.d/50-layout.conf $'layout=bls\n'
run_script "$SCRIPT" "$EDID"
status_is 0 "a drop-in of /usr/local/lib hides the one of the same name in /usr/lib"

kernel_install_layout_case usr/lib/kernel/install.conf.d/50-layout.conf $'layout=uki\n'
mkdir -p "$ROOT/etc/kernel/install.conf.d/50-layout.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "a folder is no drop-in, and hides none"

kernel_install_layout_case run/kernel/install.conf $'layout=uki\n' usr/local/lib/kernel/install.conf $'layout=bls\n'
run_script "$SCRIPT" "$EDID"
status_is 0 "the install.conf of /run wins over the /usr/local/lib one"

kernel_install_layout_case usr/local/lib/kernel/install.conf $'layout=uki\n' usr/lib/kernel/install.conf $'layout=bls\n'
run_script "$SCRIPT" "$EDID"
status_is 0 "the install.conf of /usr/local/lib wins over the /usr/lib one"

kernel_install_layout_case etc/kernel/install.conf 'layout=bls' etc/kernel/install.conf.d/50-uki.conf $'layout=uki\n'
run_script "$SCRIPT" "$EDID"
status_is 0 "an install.conf with no line break at its end does not join the next file"

kernel_install_layout_case etc/kernel/install.conf $'layout="uki" \n'
run_script "$SCRIPT" "$EDID"
status_is 0 "reads a layout= in quotes, with a blank after it"

uki
stub mkinitcpio
mkdir -p "$ROOT/etc/mkinitcpio.d" "$ROOT/etc/kernel"
printf 'default_uki="/efi/EFI/Linux/arch-linux.efi"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
printf '  \n' > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI with a blank /etc/kernel/cmdline"
check "a blank /etc/kernel/cmdline takes the running command line" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw quiet my.initrd=keep $PARAMETERS"
check "keeps the blank /etc/kernel/cmdline it replaced" test "$(cat "$ROOT/etc/kernel/cmdline.before-edid")" = "  "
check "a blank file that was there gets no absence mark" test ! -e "$ROOT/etc/kernel/cmdline.absent-before-edid"

uki
stub mkinitcpio
mkdir -p "$ROOT/etc/mkinitcpio.d" "$ROOT/etc/kernel"
printf 'default_uki="/efi/EFI/Linux/arch-linux.efi"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
printf '# root=UUID=old\n' > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI with only a comment in /etc/kernel/cmdline"
check "a comment alone is no command line: takes the running one, after the comment" test "$(cat "$ROOT/etc/kernel/cmdline")" = "$(printf '%s\n' '# root=UUID=old' "root=UUID=abc rw quiet my.initrd=keep $PARAMETERS")"
check "keeps the file with only a comment" test "$(cat "$ROOT/etc/kernel/cmdline.before-edid")" = "# root=UUID=old"

uki
stub mkinitcpio
mkdir -p "$ROOT/etc/mkinitcpio.d" "$ROOT/etc/kernel"
printf 'default_uki="/efi/EFI/Linux/arch-linux.efi"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
printf '# one\n\n  # two' > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
check "keeps every comment line, the last one with no line break too, and drops the blank lines" test "$(cat "$ROOT/etc/kernel/cmdline")" = "$(printf '%s\n' '# one' '  # two' "root=UUID=abc rw quiet my.initrd=keep $PARAMETERS")"

uki
stub kernel-install
mkdir -p "$ROOT/etc/kernel/install.conf" "$ROOT/usr/lib/kernel"
printf 'layout=uki\n' > "$ROOT/usr/lib/kernel/install.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "a folder is no /etc/kernel/install.conf"
called "kernel-install add $KERNEL_VERSION $ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"

uki
stub mkinitcpio
mkdir -p "$ROOT/etc/mkinitcpio.d" "$ROOT/etc/kernel"
printf 'default_uki="/efi/EFI/Linux/arch-linux.efi"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
run_script "$SCRIPT" "$EDID"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs again in a UKI whose /etc/kernel/cmdline the script wrote"
check "running again keeps no copy of the file it wrote" test ! -e "$ROOT/etc/kernel/cmdline.before-edid"
check "running again does not duplicate the parameters" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw quiet my.initrd=keep $PARAMETERS"
check "the mark holds what the script wrote last" cmp "$ROOT/etc/kernel/cmdline" "$ROOT/etc/kernel/cmdline.absent-before-edid"

# The user added an argument to the /etc/kernel/cmdline the script wrote: it holds the parameters
printf '%s mitigations=off\n' "$(cat "$ROOT/etc/kernel/cmdline")" > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs again after a hand edit of the /etc/kernel/cmdline the script wrote"
check "the file still holds the parameters: the mark stays" test -e "$ROOT/etc/kernel/cmdline.absent-before-edid"
check "keeps no copy that would bring the parameters back on an undo" test ! -e "$ROOT/etc/kernel/cmdline.before-edid"
check "keeps the argument the user added" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw quiet my.initrd=keep mitigations=off $PARAMETERS"
check "the mark holds what the script wrote last after the hand edit" cmp "$ROOT/etc/kernel/cmdline" "$ROOT/etc/kernel/cmdline.absent-before-edid"

# The user added a line after video=HDMI-A-1:e: a line break is a blank between arguments too
printf 'nomodeset\n' >> "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs again after a line added to the /etc/kernel/cmdline the script wrote"
check "with the parameters before a line break, the mark stays" test -e "$ROOT/etc/kernel/cmdline.absent-before-edid"
check "with the parameters before a line break, keeps no copy that would bring them back on an undo" test ! -e "$ROOT/etc/kernel/cmdline.before-edid"
check "keeps the line the user added" test "$(cat "$ROOT/etc/kernel/cmdline")" = "$(printf '%s\n' "root=UUID=abc rw quiet my.initrd=keep mitigations=off $PARAMETERS" nomodeset)"

# The user deleted /etc/kernel/cmdline but not its mark, and wrote one since
rm "$ROOT/etc/kernel/cmdline"
printf 'root=UUID=mine rw\n' > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs over a mark left from a file deleted since"
check "a stale mark goes" test ! -e "$ROOT/etc/kernel/cmdline.absent-before-edid"
check "keeps the file the user wrote after the stale mark" test "$(cat "$ROOT/etc/kernel/cmdline.before-edid")" = "root=UUID=mine rw"
check "adds the parameters to the file the user wrote" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=mine rw $PARAMETERS"

uki
stub mkinitcpio
mkdir -p "$ROOT/etc/mkinitcpio.d"
printf 'default_uki="/efi/EFI/Linux/arch-linux.efi"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
rm "$ROOT/proc/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when the running command line cannot be read"
contains "$ERRORS" "Cannot read $ROOT/proc/cmdline, the running command line" "says it cannot read the running command line"
check "leaves no /etc/kernel/cmdline when the running command line cannot be read" test ! -e "$ROOT/etc/kernel/cmdline"
check "leaves no mark when the running command line cannot be read" test ! -e "$ROOT/etc/kernel/cmdline.absent-before-edid"
not_called "mkinitcpio -P"

# mkinitcpio adds /etc/cmdline.d/*.conf to /etc/kernel/cmdline
uki
stub mkinitcpio
mkdir -p "$ROOT/etc/mkinitcpio.d" "$ROOT/etc/cmdline.d"
printf 'default_uki="/efi/EFI/Linux/arch-linux.efi"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
printf '%s\n' '# drm.edid_firmware=DP-9:edid/commented.bin was here' 'drm.edid_firmware=DP-2:edid/kvm-1080p.bin root=UUID=abc rw drm.edid_firmware=DP-3:edid/b.bin,HDMI-A-1:edid/old.bin' > "$ROOT/etc/cmdline.d/root.conf"
printf 'quiet\n' > "$ROOT/etc/cmdline.d/quiet.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI whose command line is in /etc/cmdline.d"
check "writes our parameters in a file of their own in /etc/cmdline.d, with the user's entries" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$FIRMWARE,DP-2:edid/kvm-1080p.bin,DP-3:edid/b.bin $VIDEO"
check "writes no /etc/kernel/cmdline next to /etc/cmdline.d" test ! -e "$ROOT/etc/kernel/cmdline"
check "leaves the files of /etc/cmdline.d alone" test "$(cat "$ROOT/etc/cmdline.d/quiet.conf")" = quiet
called "mkinitcpio -P"

run_script "$SCRIPT" "$EDID"
check "running again keeps our file in /etc/cmdline.d as it was" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$FIRMWARE,DP-2:edid/kvm-1080p.bin,DP-3:edid/b.bin $VIDEO"

# Our file of an earlier run, 99-virtual-monitor.conf, came before root.conf under sort -V
uki
stub mkinitcpio
mkdir -p "$ROOT/etc/mkinitcpio.d" "$ROOT/etc/cmdline.d"
printf 'default_uki="/efi/EFI/Linux/arch-linux.efi"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
printf 'root=UUID=abc rw drm.edid_firmware=DP-1:edid/mine.bin\n' > "$ROOT/etc/cmdline.d/root.conf"
printf 'drm.edid_firmware=DP-1:edid/mine.bin,DP-2:edid/virtual-monitor.bin video=DP-2:e\n' > "$ROOT/etc/cmdline.d/99-virtual-monitor.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI with our file of an earlier run in /etc/cmdline.d"
check "removes our file under its old name" test ! -e "$ROOT/etc/cmdline.d/99-virtual-monitor.conf"
check "the new file has the user's entry once" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$FIRMWARE,DP-1:edid/mine.bin $VIDEO"

# mkinitcpio reads /etc/kernel/cmdline before /etc/cmdline.d: ours goes in our file there all the same
uki_with_command_line_folder() {
    uki
    stub mkinitcpio
    mkdir -p "$ROOT/etc/mkinitcpio.d" "$ROOT/etc/cmdline.d" "$ROOT/etc/kernel"
    printf 'default_uki="/efi/EFI/Linux/arch-linux.efi"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
}

uki_with_command_line_folder
printf '%s\n' '# a comment' 'root=UUID=abc rw drm.edid_firmware=DP-1:edid/mine.bin,DP-2:edid/virtual-monitor.bin' 'video=DP-2:e quiet' > "$ROOT/etc/kernel/cmdline"
printf 'lsm=landlock drm.edid_firmware=DP-3:edid/c.bin\n' > "$ROOT/etc/cmdline.d/security.conf"
printf 'drm.edid_firmware=DP-2:edid/virtual-monitor.bin video=DP-2:e\n' > "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"
cp "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf" "$ROOT/etc/cmdline.d/99-virtual-monitor.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in /etc/cmdline.d with text in /etc/kernel/cmdline"
check "our file gets the parameters with the entries of /etc/kernel/cmdline and the other files" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$FIRMWARE,DP-1:edid/mine.bin,DP-3:edid/c.bin $VIDEO"
check "our words and the drm.edid_firmware= of others leave /etc/kernel/cmdline, video= of an output named on another line too" test "$(cat "$ROOT/etc/kernel/cmdline")" = "$(printf '%s\n' '# a comment' 'root=UUID=abc rw' 'quiet')"
check "keeps the original /etc/kernel/cmdline" grep -qx 'root=UUID=abc rw drm.edid_firmware=DP-1:edid/mine.bin,DP-2:edid/virtual-monitor.bin' "$ROOT/etc/kernel/cmdline.before-edid"
check "removes our file under its old name" test ! -e "$ROOT/etc/cmdline.d/99-virtual-monitor.conf"
check "leaves the other files of /etc/cmdline.d alone" test "$(cat "$ROOT/etc/cmdline.d/security.conf")" = "lsm=landlock drm.edid_firmware=DP-3:edid/c.bin"
called "mkinitcpio -P"

run_script "$SCRIPT" "$EDID"
check "running again keeps our file, each entry once" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$FIRMWARE,DP-1:edid/mine.bin,DP-3:edid/c.bin $VIDEO"
check "running again keeps /etc/kernel/cmdline" test "$(cat "$ROOT/etc/kernel/cmdline")" = "$(printf '%s\n' '# a comment' 'root=UUID=abc rw' 'quiet')"

uki_with_command_line_folder
printf 'root=UUID=abc rw drm.edid_firmware=DP-2:edid/b.bin,HDMI-A-10:edid/mine.bin\n' > "$ROOT/etc/cmdline.d/root.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in /etc/cmdline.d next to a user's entry for HDMI-A-10"
check "our file puts the entry for HDMI-A-10 before ours" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "drm.edid_firmware=HDMI-A-10:edid/mine.bin,HDMI-A-1:edid/virtual-monitor.bin,DP-2:edid/b.bin $VIDEO"

run_script "$SCRIPT" "$EDID"
check "running again keeps our file in /etc/cmdline.d in that order" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "drm.edid_firmware=HDMI-A-10:edid/mine.bin,HDMI-A-1:edid/virtual-monitor.bin,DP-2:edid/b.bin $VIDEO"

uki_with_command_line_folder
printf '# only a comment\n' > "$ROOT/etc/kernel/cmdline"
printf 'root=UUID=abc rw\n' > "$ROOT/etc/cmdline.d/root.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in /etc/cmdline.d with only a comment in /etc/kernel/cmdline"
check "leaves the comment alone, adding no line" test "$(wc -l < "$ROOT/etc/kernel/cmdline" | tr -d ' ')-$(cat "$ROOT/etc/kernel/cmdline")" = "1-# only a comment"
check "with another file in /etc/cmdline.d, writes no running command line" test ! -e "$ROOT/etc/kernel/cmdline.absent-before-edid"
check "our file holds the parameters" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$PARAMETERS"

uki_with_command_line_folder
printf 'root=UUID=abc rw\n' > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in /etc/cmdline.d with text in /etc/kernel/cmdline and no other file there"
check "keeps the text of /etc/kernel/cmdline rather than the running command line" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw"
check "our file holds the parameters next to /etc/kernel/cmdline alone" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$PARAMETERS"

# With no other file for mkinitcpio to read, ours alone would leave the UKI without the running command line
uki_with_command_line_folder
rmdir "$ROOT/etc/kernel"
mkdir -p "$ROOT/etc/cmdline.d/folder.conf" "$CASE/tmp"
TMPDIR="$CASE/tmp" run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI with an empty /etc/cmdline.d"
check "writes the running command line in /etc/kernel/cmdline, a folder named *.conf being no file" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw quiet my.initrd=keep"
check "leaves no copy of /etc/kernel/cmdline in TMPDIR" test -z "$(ls -A "$CASE/tmp")"
check "marks that the script wrote /etc/kernel/cmdline" test -e "$ROOT/etc/kernel/cmdline.absent-before-edid"
check "with nothing else in /etc/cmdline.d, our file holds our parameters" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$PARAMETERS"

run_script "$SCRIPT" "$EDID"
check "running again keeps no copy of /etc/kernel/cmdline, which the script wrote" test ! -e "$ROOT/etc/kernel/cmdline.before-edid"

uki_with_command_line_folder
printf '# only a comment\n' > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in /etc/cmdline.d with only a comment in /etc/kernel/cmdline and no other file"
check "writes the running command line after the comment" test "$(cat "$ROOT/etc/kernel/cmdline")" = "$(printf '%s\n' '# only a comment' 'root=UUID=abc rw quiet my.initrd=keep')"
check "keeps the /etc/kernel/cmdline with only a comment" test "$(cat "$ROOT/etc/kernel/cmdline.before-edid")" = "# only a comment"

for name in zz-virtual-monitor.conf 99-virtual-monitor.conf; do
    uki_with_command_line_folder
    printf '\n' > "$ROOT/etc/kernel/cmdline"
    printf 'drm.edid_firmware=DP-2:edid/virtual-monitor.bin video=DP-2:e\n' > "$ROOT/etc/cmdline.d/$name"
    run_script "$SCRIPT" "$EDID"
    status_is 0 "installs with only our $name of an earlier run in /etc/cmdline.d"
    check "our $name is no other file: writes the running command line in the blank /etc/kernel/cmdline" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw quiet my.initrd=keep"
    check "keeps the blank /etc/kernel/cmdline" test -e "$ROOT/etc/kernel/cmdline.before-edid"
    check "with $name, our file holds our parameters" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$PARAMETERS"
done

uki_with_command_line_folder
echo "root=UUID=abc BOOT_IMAGE=/vmlinuz rw drm.edid_firmware=DP-1:edid/mine.bin,HDMI-A-1:edid/virtual-monitor.bin video=HDMI-A-1:e" > "$ROOT/proc/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with our parameters in the running command line"
check "the running command line goes in /etc/kernel/cmdline without our words" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw"
check "its entries of others go in our file" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$FIRMWARE,DP-1:edid/mine.bin $VIDEO"

# mkinitcpio joins /etc/kernel/cmdline and the files of /etc/cmdline.d, ours last: a -- before ours
# would hand the parameters to init
uki_with_command_line_folder
printf 'root=UUID=abc rw -- single\n' > "$ROOT/etc/kernel/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a -- in /etc/kernel/cmdline, which mkinitcpio reads before our file"
contains "$ERRORS" "The kernel parameters would come after a -- word in $ROOT/etc/kernel/cmdline or a file of $ROOT/etc/cmdline.d, which mkinitcpio reads before $ROOT/etc/cmdline.d/zz-virtual-monitor.conf: the kernel hands the words after it to init." "names the -- before our file"
contains "$ERRORS" "Add them by hand before the --, then run mkinitcpio -P: $PARAMETERS" "gives the parameters to add before the --"
check "writes no file in /etc/cmdline.d after a --" test ! -e "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"
check "leaves /etc/kernel/cmdline as it was on a --" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw -- single"
check "keeps no copy of the unchanged /etc/kernel/cmdline" test ! -e "$ROOT/etc/kernel/cmdline.before-edid"
not_called "mkinitcpio -P"
not_contains "$OUTPUT" "Done" "does not say Done on a -- before our file"

# The check reads /etc/kernel/cmdline as it will be: our words of an earlier run and the
# drm.edid_firmware= of others leave it for our file, and the -- stays (WORDS BEFORE THE --, then the
# parameters to add by hand)
command_line_folder_init_case() {
    uki_with_command_line_folder
    printf '%s\n' "root=UUID=abc rw $1 -- single" > "$ROOT/etc/kernel/cmdline"
    cp "$ROOT/etc/kernel/cmdline" "$CASE/cmdline.before"
    run_script "$SCRIPT" "$EDID"
    status_is 1 "stops on a -- in /etc/kernel/cmdline after $1"
    contains "$ERRORS" "Add them by hand before the --, then run mkinitcpio -P: $2" "gives the parameters to add before the --, after $1"
    check "writes no file in /etc/cmdline.d after a -- that follows $1" test ! -e "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"
    check "leaves /etc/kernel/cmdline as it was, with $1" cmp "$CASE/cmdline.before" "$ROOT/etc/kernel/cmdline"
    check "keeps no copy of the unchanged /etc/kernel/cmdline, with $1" test ! -e "$ROOT/etc/kernel/cmdline.before-edid"
    not_called "mkinitcpio -P"
    not_contains "$OUTPUT" "Done" "does not say Done on a -- after $1"
}

command_line_folder_init_case "$PARAMETERS" "$PARAMETERS"
command_line_folder_init_case "$FIRMWARE,DP-2:edid/a.bin $VIDEO" "$FIRMWARE,DP-2:edid/a.bin $VIDEO"
command_line_folder_init_case "drm.edid_firmware=DP-2:edid/a.bin" "$FIRMWARE,DP-2:edid/a.bin $VIDEO"

# mkinitcpio reads the *.conf files of /etc/cmdline.d and its folders (find -xtype f), also hidden
# ones and through a link to a file, not inside a linked folder
uki_with_command_line_folder
mkdir -p "$ROOT/etc/cmdline.d/display" "$ROOT/etc/elsewhere"
printf 'root=UUID=abc rw\n' > "$ROOT/etc/cmdline.d/root.conf"
printf 'drm.edid_firmware=DP-2:edid/a.bin\n' > "$ROOT/etc/cmdline.d/display/edid.conf"
printf 'drm.edid_firmware=DP-3:edid/b.bin\n' > "$ROOT/etc/cmdline.d/.hidden.conf"
printf 'drm.edid_firmware=DP-4:edid/c.bin\n' > "$ROOT/etc/elsewhere/linked.conf"
printf 'drm.edid_firmware=DP-5:edid/d.bin\n' > "$ROOT/etc/elsewhere/other.conf"
ln -s ../elsewhere/linked.conf "$ROOT/etc/cmdline.d/link.conf"
ln -s ../elsewhere "$ROOT/etc/cmdline.d/folder"
ln -s ../elsewhere/missing.conf "$ROOT/etc/cmdline.d/broken.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with files in a folder of /etc/cmdline.d"
check "our file holds the entries of a folder, a hidden file and a link to a file, in mkinitcpio's order, not those of a linked folder" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$FIRMWARE,DP-3:edid/b.bin,DP-2:edid/a.bin,DP-4:edid/c.bin $VIDEO"
check "leaves the file in a folder of /etc/cmdline.d alone" test "$(cat "$ROOT/etc/cmdline.d/display/edid.conf")" = "drm.edid_firmware=DP-2:edid/a.bin"
called "mkinitcpio -P"

# mkinitcpio sorts them with sort -V: numbers by value, the name without its suffix first, ~ before
# the end of a name and letters before other characters, names that compare equal in byte order
uki_with_command_line_folder
mkdir -p "$ROOT/etc/cmdline.d/display"
index=10
for name in a-b ab a a.cfg 'a~1' a1 a01 100-x 11-y 10-a 9-b 2-y 01-x display/edid; do
    index=$((index + 1))
    printf 'drm.edid_firmware=DP-%s:edid/%s.bin\n' "$index" "${name//[\/~]/-}" > "$ROOT/etc/cmdline.d/$name.conf"
done
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with files of /etc/cmdline.d in the version order of mkinitcpio"
check "our file holds their entries in mkinitcpio's order" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$FIRMWARE,DP-23:edid/01-x.bin,DP-22:edid/2-y.bin,DP-21:edid/9-b.bin,DP-20:edid/10-a.bin,DP-19:edid/11-y.bin,DP-18:edid/100-x.bin,DP-15:edid/a-1.bin,DP-14:edid/a.cfg.bin,DP-13:edid/a.bin,DP-17:edid/a01.bin,DP-16:edid/a1.bin,DP-12:edid/ab.bin,DP-11:edid/a-b.bin,DP-24:edid/display-edid.bin $VIDEO"

uki_with_command_line_folder
mkdir -p "$ROOT/etc/cmdline.d/init"
printf 'root=UUID=abc rw\n' > "$ROOT/etc/cmdline.d/root.conf"
printf -- '-- single\n' > "$ROOT/etc/cmdline.d/init/single.conf"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a -- in a file of a folder of /etc/cmdline.d"
contains "$ERRORS" "Add them by hand before the --, then run mkinitcpio -P: $PARAMETERS" "gives the parameters to add before the -- of a folder"
check "writes no file in /etc/cmdline.d after a -- in a folder there" test ! -e "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"
not_called "mkinitcpio -P"

# zz_mine.conf and zz/ come after zz-virtual-monitor.conf: a drm.edid_firmware= there, before a --,
# would take the place of ours
uki_with_command_line_folder
mkdir -p "$ROOT/etc/cmdline.d/zz"
printf 'root=UUID=abc rw\n' > "$ROOT/etc/kernel/cmdline"
printf 'quiet drm.edid_firmware=DP-2:edid/a.bin\n' > "$ROOT/etc/cmdline.d/zz_mine.conf"
printf 'splash\n' > "$ROOT/etc/cmdline.d/zz/plain.conf"
printf '# drm.edid_firmware=DP-9:edid/old.bin\n' > "$ROOT/etc/cmdline.d/zz/comment.conf"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a drm.edid_firmware= in a file of /etc/cmdline.d read after ours"
contains "$ERRORS" "mkinitcpio would not pass the kernel parameters: a file of $ROOT/etc/cmdline.d read after $ROOT/etc/cmdline.d/zz-virtual-monitor.conf adds a drm.edid_firmware= or a video=HDMI-A-1: after ours:" "says a file after ours adds a drm.edid_firmware="
check "names only the file after ours with a drm.edid_firmware= outside comments" test "$(grep '^    ' "$ERRORS")" = "    $ROOT/etc/cmdline.d/zz_mine.conf"
contains "$ERRORS" "Put them by hand in place of that one (they hold the entries of a drm.edid_firmware=), then run mkinitcpio -P: $FIRMWARE,DP-2:edid/a.bin $VIDEO" "gives the parameters with the entry of the later file"
check "writes no file in /etc/cmdline.d before a later drm.edid_firmware=" test ! -e "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"
check "leaves /etc/kernel/cmdline as it was before a later drm.edid_firmware=" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw"
check "keeps no copy of /etc/kernel/cmdline before a later drm.edid_firmware=" test ! -e "$ROOT/etc/kernel/cmdline.before-edid"
not_called "mkinitcpio -P"

# The kernel keeps the last video= of an output: one in a file read after ours drops ours
uki_with_command_line_folder
printf 'root=UUID=abc rw\n' > "$ROOT/etc/cmdline.d/root.conf"
printf 'video=HDMI-A-1:d\n' > "$ROOT/etc/cmdline.d/zz-zmine.conf"
printf 'video=DP-1:d\n' > "$ROOT/etc/cmdline.d/zz-zy.conf"
printf '# video=HDMI-A-1:d\n' > "$ROOT/etc/cmdline.d/zz-zx.conf"
printf 'myvideo=HDMI-A-1:d nodrm.edid_firmware=DP-2:edid/a.bin\n' > "$ROOT/etc/cmdline.d/zz-zw.conf"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a video= of the output in a file of /etc/cmdline.d read after ours"
contains "$ERRORS" "adds a drm.edid_firmware= or a video=HDMI-A-1: after ours:" "says a file after ours adds a video= of the output"
check "names only the file after ours with a video= of the output outside comments and other words" test "$(grep '^    ' "$ERRORS")" = "    $ROOT/etc/cmdline.d/zz-zmine.conf"
contains "$ERRORS" "then run mkinitcpio -P: $PARAMETERS" "gives the parameters for the later video="
check "writes no file in /etc/cmdline.d before a later video= of the output" test ! -e "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"
not_called "mkinitcpio -P"

# A video= of the output in a file read before ours does no harm
uki_with_command_line_folder
printf 'root=UUID=abc rw video=HDMI-A-1:d\n' > "$ROOT/etc/cmdline.d/root.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a video= of the output in a file of /etc/cmdline.d read before ours"
check "our file holds the parameters after the earlier video= of the output" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$PARAMETERS"
check "the earlier file keeps its video=" test "$(cat "$ROOT/etc/cmdline.d/root.conf")" = "root=UUID=abc rw video=HDMI-A-1:d"
called "mkinitcpio -P"

uki_with_command_line_folder
printf 'root=UUID=abc rw\n' > "$ROOT/etc/cmdline.d/root.conf"
printf 'quiet\n' > "$ROOT/etc/cmdline.d/zz_mine.conf"
printf 'myvideo=HDMI-A-1:d nodrm.edid_firmware=DP-2:edid/a.bin\n' > "$ROOT/etc/cmdline.d/zz_other.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a file of /etc/cmdline.d after ours that adds other words"
check "our file holds the parameters next to a later file without drm.edid_firmware=" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$PARAMETERS"
called "mkinitcpio -P"

# A comment of a file read after ours hands the kernel nothing
uki_with_command_line_folder
printf 'root=UUID=abc rw\n' > "$ROOT/etc/cmdline.d/root.conf"
printf '%s\n' '# drm.edid_firmware=DP-9:edid/old.bin' 'quiet' > "$ROOT/etc/cmdline.d/zz_mine.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a drm.edid_firmware= in a comment of a file after ours"
check "our file holds the parameters next to a comment after ours" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$PARAMETERS"

uki_with_command_line_folder
printf 'root=UUID=abc rw\n' > "$ROOT/etc/cmdline.d/root.conf"
printf '%s\n' '# a note' 'drm.edid_firmware=DP-2:edid/a.bin' > "$ROOT/etc/cmdline.d/zz_mine.conf"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a drm.edid_firmware= after a comment in a file read after ours"
check "writes no file in /etc/cmdline.d before a later drm.edid_firmware= after a comment" test ! -e "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"

# mkinitcpio reads no link to a folder, even one named *.conf: with no other file, /etc/kernel/cmdline
# starts from the running command line
uki_with_command_line_folder
mkdir -p "$ROOT/etc/folder.conf"
ln -s ../folder.conf "$ROOT/etc/cmdline.d/linked.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a link to a folder named *.conf in /etc/cmdline.d"
check "a link to a folder is no file: writes the running command line in /etc/kernel/cmdline" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw quiet my.initrd=keep"

# /etc/kernel/cmdline with text does not start from the running command line: the entries of others
# there are no part of ours
uki_with_command_line_folder
printf 'root=UUID=abc rw\n' > "$ROOT/etc/kernel/cmdline"
echo "root=UUID=abc rw drm.edid_firmware=DP-2:edid/a.bin" > "$ROOT/proc/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with /etc/kernel/cmdline and an entry of others in the running command line"
check "our file holds no entry of the running command line" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$PARAMETERS"

uki_with_command_line_folder
printf 'root=UUID=abc rw\n' > "$ROOT/etc/cmdline.d/root.conf"
printf -- '-- single drm.edid_firmware=DP-2:edid/a.bin\n' > "$ROOT/etc/cmdline.d/zz_mine.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a drm.edid_firmware= after a -- in a file after ours, which the kernel hands to init"
called "mkinitcpio -P"

uki_with_command_line_folder
printf 'quiet\n' > "$ROOT/etc/cmdline.d/quiet.conf"
printf 'root=UUID=abc rw -- single\n' > "$ROOT/etc/cmdline.d/root.conf"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on a -- in another file of /etc/cmdline.d, with no /etc/kernel/cmdline"
check "writes no file in /etc/cmdline.d after a -- there" test ! -e "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"

# /etc/kernel/cmdline would start from a running command line with a --: the check reads it there
# first, and the stop leaves /etc/kernel/cmdline as it was, or absent (WHAT WAS THERE)
running_command_line_init_case() {
    echo "root=UUID=abc rw quiet -- single" > "$ROOT/proc/cmdline"
    mkdir -p "$CASE/tmp"
    TMPDIR="$CASE/tmp" run_script "$SCRIPT" "$EDID"
    status_is 1 "stops on a -- in the running command line that /etc/kernel/cmdline would start from, $1"
    contains "$ERRORS" "The kernel parameters would come after a -- word in the running command line, $ROOT/proc/cmdline, which $ROOT/etc/kernel/cmdline would start from: the kernel hands the words after it to init." "names the running command line, $1"
    contains "$ERRORS" "Add them by hand before the --, then run mkinitcpio -P: $PARAMETERS" "gives the parameters to add before the -- of the running command line, $1"
    check "writes no file in /etc/cmdline.d after a -- of the running command line, $1" test ! -e "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"
    check "writes no absence mark on a -- of the running command line, $1" test ! -e "$ROOT/etc/kernel/cmdline.absent-before-edid"
    check "keeps no copy of /etc/kernel/cmdline on a -- of the running command line, $1" test ! -e "$ROOT/etc/kernel/cmdline.before-edid"
    check "leaves no copy of /etc/kernel/cmdline in TMPDIR on a stop, $1" test -z "$(ls -A "$CASE/tmp")"
    not_called "mkinitcpio -P"
    not_contains "$OUTPUT" "Done" "does not say Done on a -- of the running command line, $1"
}

uki_with_command_line_folder
rmdir "$ROOT/etc/kernel"
running_command_line_init_case "with no /etc/kernel/cmdline"
check "writes no /etc/kernel/cmdline on a -- of the running command line" test ! -e "$ROOT/etc/kernel/cmdline"

uki_with_command_line_folder
printf '# only a comment\n' > "$ROOT/etc/kernel/cmdline"
running_command_line_init_case "with only a comment in /etc/kernel/cmdline"
check "leaves the /etc/kernel/cmdline with only a comment as it was on a -- of the running command line" test "$(cat "$ROOT/etc/kernel/cmdline")" = "# only a comment"

uki_with_command_line_folder
rmdir "$ROOT/etc/kernel"
rm "$ROOT/proc/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops in /etc/cmdline.d when the running command line cannot be read"
contains "$ERRORS" "Cannot read $ROOT/proc/cmdline, the running command line, to start /etc/kernel/cmdline from." "says it cannot read the running command line for /etc/cmdline.d"
check "writes no /etc/kernel/cmdline when the running command line cannot be read for /etc/cmdline.d" test ! -e "$ROOT/etc/kernel/cmdline"
check "writes no file in /etc/cmdline.d when the running command line cannot be read" test ! -e "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"
not_called "mkinitcpio -P"

# mkinitcpio ends every line it reads: the last line of a file without a line break at its end
# stays apart from the first line of the next file
uki_with_command_line_folder
printf 'root=UUID=abc rw drm.edid_firmware=DP-2:edid/a.bin' > "$ROOT/etc/kernel/cmdline"
printf 'quiet\n' > "$ROOT/etc/cmdline.d/quiet.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with an /etc/kernel/cmdline that has no line break at its end"
check "the entry of /etc/kernel/cmdline without a line break at its end stays apart from the next file" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$FIRMWARE,DP-2:edid/a.bin $VIDEO"
check "the drm.edid_firmware= of others leaves the /etc/kernel/cmdline without a line break at its end" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw"

uki_with_command_line_folder
printf 'drm.edid_firmware=DP-2:edid/a.bin' > "$ROOT/etc/cmdline.d/a.conf"
printf 'drm.edid_firmware=DP-3:edid/b.bin' > "$ROOT/etc/cmdline.d/b.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with files of /etc/cmdline.d that have no line break at their end"
check "the entries of files without a line break at their end stay apart" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$FIRMWARE,DP-2:edid/a.bin,DP-3:edid/b.bin $VIDEO"

uki_with_command_line_folder
printf '%s' "$FIRMWARE,DP-1:edid/mine.bin $VIDEO" > "$ROOT/etc/cmdline.d/99-virtual-monitor.conf"
printf 'drm.edid_firmware=DP-3:edid/b.bin\n' > "$ROOT/etc/cmdline.d/b.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with our file of an earlier run without a line break at its end"
check "the entries of our file of an earlier run without a line break at its end stay apart from the next file" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$FIRMWARE,DP-1:edid/mine.bin,DP-3:edid/b.bin $VIDEO"

uki_with_command_line_folder
printf '%s\n' '# root=UUID=abc -- single' 'root=UUID=abc rw' > "$ROOT/etc/kernel/cmdline"
printf '%s\n' '# -- here too' 'quiet' > "$ROOT/etc/cmdline.d/quiet.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "a -- in a comment of /etc/kernel/cmdline or /etc/cmdline.d hands nothing to init"
check "our file holds the parameters next to a -- in comments" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$PARAMETERS"

# Ours is written whole first: a failed write (a full disk) loses neither the user's entry in our
# file of an earlier run nor the one in /etc/kernel/cmdline
uki_with_command_line_folder
printf 'root=UUID=abc rw drm.edid_firmware=DP-3:edid/c.bin\n' > "$ROOT/etc/kernel/cmdline"
printf '%s\n' "$FIRMWARE,DP-1:edid/mine.bin $VIDEO" > "$ROOT/etc/cmdline.d/99-virtual-monitor.conf"
printf '%s\n' "$PARAMETERS" > "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"
cp "$ROOT/etc/kernel/cmdline" "$CASE/cmdline.before"
cp "$ROOT/etc/cmdline.d/99-virtual-monitor.conf" "$CASE/old-drop-in.before"
failing_copy "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when our file of /etc/cmdline.d cannot be written"
check "a failed write keeps our file of an earlier run, with the user's entry" cmp "$CASE/old-drop-in.before" "$ROOT/etc/cmdline.d/99-virtual-monitor.conf"
check "a failed write keeps the user's entry in /etc/kernel/cmdline" cmp "$CASE/cmdline.before" "$ROOT/etc/kernel/cmdline"
check "a failed write leaves our file as it was" test "$(cat "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf")" = "$PARAMETERS"
not_called "mkinitcpio -P"

uki
stub mkinitcpio
mkdir -p "$ROOT/etc/mkinitcpio.d"
printf 'default_uki="/efi/EFI/Linux/arch-linux.efi"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
: > "$ROOT/etc/cmdline.d"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI with a file named /etc/cmdline.d"
check "a file is no /etc/cmdline.d: writes /etc/kernel/cmdline" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw quiet my.initrd=keep $PARAMETERS"

uki
stub kernel-install
mkdir -p "$ROOT/etc/kernel" "$ROOT/etc/cmdline.d"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI that kernel-install builds, /etc/cmdline.d there"
check "kernel-install does not read /etc/cmdline.d: writes /etc/kernel/cmdline" test "$(cat "$ROOT/etc/kernel/cmdline")" = "root=UUID=abc rw quiet my.initrd=keep $PARAMETERS"
check "writes nothing in /etc/cmdline.d for kernel-install" test ! -e "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"

# Debian and Ubuntu keep the kernel only in /boot
uki
stub kernel-install
mkdir -p "$ROOT/etc/kernel" "$ROOT/boot"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
rm "$ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"
: > "$ROOT/boot/vmlinuz-$KERNEL_VERSION"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI that kernel-install builds from /boot/vmlinuz-VERSION"
called "kernel-install add $KERNEL_VERSION $ROOT/boot/vmlinuz-$KERNEL_VERSION"

uki
stub kernel-install
mkdir -p "$ROOT/etc/kernel" "$ROOT/boot"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
: > "$ROOT/boot/vmlinuz-$KERNEL_VERSION"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI with the kernel in both places"
called "kernel-install add $KERNEL_VERSION $ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"
check "takes the kernel of /usr/lib/modules first, alone" test "$(grep -c vmlinuz "$CALLS")" = 1

uki
stub kernel-install
mkdir -p "$ROOT/etc/kernel" "$ROOT/boot"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
rm "$ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"
mkdir "$ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"
: > "$ROOT/boot/vmlinuz-$KERNEL_VERSION"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI with a folder named vmlinuz in /usr/lib/modules"
called "kernel-install add $KERNEL_VERSION $ROOT/boot/vmlinuz-$KERNEL_VERSION"

# arm64 (openSUSE), ppc64le, s390x and 32-bit ARM name the kernel Image, vmlinux, image and zImage.
# macOS's file system ignores case, so there the image file counts as Image too: the path is
# compared without case
for name in Image vmlinux image zImage; do
    uki
    stub kernel-install
    mkdir -p "$ROOT/etc/kernel" "$ROOT/boot"
    printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
    rm "$ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"
    : > "$ROOT/boot/$name-$KERNEL_VERSION"
    run_script "$SCRIPT" "$EDID"
    status_is 0 "installs in a UKI that kernel-install builds from /boot/$name-VERSION"
    check "called: kernel-install add with /boot/$name-VERSION" grep -qixF -- "kernel-install add $KERNEL_VERSION $ROOT/boot/$name-$KERNEL_VERSION" "$CALLS"
done

uki
stub kernel-install
mkdir -p "$ROOT/etc/kernel" "$ROOT/boot"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
mv "$ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz" "$ROOT/usr/lib/modules/$KERNEL_VERSION/Image"
: > "$ROOT/boot/vmlinuz-$KERNEL_VERSION"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI with an Image in /usr/lib/modules and a vmlinuz in /boot"
called "kernel-install add $KERNEL_VERSION $ROOT/boot/vmlinuz-$KERNEL_VERSION"

uki
stub kernel-install
mkdir -p "$ROOT/etc/kernel"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
rm "$ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when kernel-install has no kernel to build the UKI from"
contains "$ERRORS" "No kernel $KERNEL_VERSION for kernel-install to build the UKI from: neither $ROOT/usr/lib/modules/$KERNEL_VERSION/NAME nor $ROOT/boot/NAME-$KERNEL_VERSION exists, NAME being vmlinuz, Image, vmlinux, image or zImage. Nothing was changed." "says which kernel is missing"
check "with no kernel, copies no EDID" test ! -e "$ROOT/lib/firmware"
check "with no kernel, writes no /etc/kernel/cmdline" test ! -e "$ROOT/etc/kernel/cmdline"
not_called kernel-install

# The newest kernel boots first, and may be an update waiting for the reboot: kernel-install builds
# the UKI of every kernel, the running one first, then the others in byte order; a folder of
# /usr/lib/modules with no kernel image is what a removed kernel left
uki
stub kernel-install
mkdir -p "$ROOT/etc/kernel" "$ROOT/usr/lib/modules/6.2.0-new" "$ROOT/usr/lib/modules/6.0.0-old" "$ROOT/usr/lib/modules/5.10.0-old"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
: > "$ROOT/usr/lib/modules/6.2.0-new/vmlinuz"
: > "$ROOT/usr/lib/modules/5.10.0-old/vmlinuz"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in the UKIs of every kernel that kernel-install builds"
check "builds the UKI of the running kernel first, then of the others in byte order, once each" test "$(grep '^kernel-install' "$CALLS")" = "$(printf '%s\n' "kernel-install add $KERNEL_VERSION $ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz" "kernel-install add 5.10.0-old $ROOT/usr/lib/modules/5.10.0-old/vmlinuz" "kernel-install add 6.2.0-new $ROOT/usr/lib/modules/6.2.0-new/vmlinuz")"
contains "$OUTPUT" "    No kernel image for 6.0.0-old, neither $ROOT/usr/lib/modules/6.0.0-old/NAME nor $ROOT/boot/NAME-6.0.0-old, NAME being vmlinuz, Image, vmlinux, image or zImage (a removed kernel left its modules): no UKI to build." "notes the folder of modules with no kernel"
not_called "kernel-install add 6.0.0-old"
contains "$OUTPUT" "Done" "says Done with a folder of modules left by a removed kernel"

# The running kernel counts with its image in /boot and no folder of /usr/lib/modules
uki
stub kernel-install
mkdir -p "$ROOT/etc/kernel" "$ROOT/boot"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
rm -r "$ROOT/usr/lib/modules/$KERNEL_VERSION"
: > "$ROOT/boot/vmlinuz-$KERNEL_VERSION"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI whose running kernel has no folder of /usr/lib/modules"
check "builds the UKI of the running kernel alone" test "$(grep '^kernel-install' "$CALLS")" = "kernel-install add $KERNEL_VERSION $ROOT/boot/vmlinuz-$KERNEL_VERSION"
not_contains "$OUTPUT" "No kernel image" "notes no folder of modules when there is none"

# An old kernel may no longer build (dracut fails on it): it gets a note, and the others their UKI
uki
stub kernel-install '[[ "$2" != 5.10.0-old ]] || { echo "dracut failed" >&2; exit 1; }'
mkdir -p "$ROOT/etc/kernel" "$ROOT/usr/lib/modules/5.10.0-old" "$ROOT/usr/lib/modules/6.2.0-new"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
: > "$ROOT/usr/lib/modules/5.10.0-old/vmlinuz"
: > "$ROOT/usr/lib/modules/6.2.0-new/vmlinuz"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI when kernel-install fails for an old kernel"
check "builds the running kernel's UKI first and still the newer one after the failure" test "$(grep '^kernel-install' "$CALLS")" = "$(printf '%s\n' "kernel-install add $KERNEL_VERSION $ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz" "kernel-install add 5.10.0-old $ROOT/usr/lib/modules/5.10.0-old/vmlinuz" "kernel-install add 6.2.0-new $ROOT/usr/lib/modules/6.2.0-new/vmlinuz")"
contains "$OUTPUT" "    kernel-install could not build the UKI of 5.10.0-old: it keeps the command line it had." "notes the kernel whose UKI failed"
not_contains "$OUTPUT" "could not build the UKI of 6.2.0-new" "notes no kernel whose UKI was built"
contains "$OUTPUT" "Done" "says Done after an old kernel failed"

uki
stub kernel-install "[[ \"\$2\" != $KERNEL_VERSION ]] || exit 1"
mkdir -p "$ROOT/etc/kernel" "$ROOT/usr/lib/modules/5.10.0-old"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
: > "$ROOT/usr/lib/modules/5.10.0-old/vmlinuz"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when kernel-install fails for the running kernel"
not_called "kernel-install add 5.10.0-old"
not_contains "$OUTPUT" "could not build the UKI" "a failure of the running kernel is no note"
not_contains "$OUTPUT" "Done" "says no Done when the running kernel's UKI failed"

# Debian and Ubuntu: initramfs-tools builds /boot/initrd.img-VERSION outside kernel-install, which
# then takes it in
debian_uki() {
    uki
    stub kernel-install
    stub update-initramfs
    stub lsinitramfs 'echo lib/firmware/edid/virtual-monitor.bin'
    mkdir -p "$ROOT/etc/kernel" "$ROOT/boot" "$ROOT/usr/lib/modules/6.2.0-new"
    printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
    rm "$ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"
    : > "$ROOT/boot/vmlinuz-$KERNEL_VERSION"
    : > "$ROOT/boot/initrd.img-$KERNEL_VERSION"
    : > "$ROOT/boot/vmlinuz-6.2.0-new"
}

debian_uki
: > "$ROOT/boot/initrd.img-6.2.0-new"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI that kernel-install builds with initramfs-tools"
check "builds and checks the running initrd, then gives each initrd to kernel-install, building the others first" test "$(grep -E '^(update-initramfs|lsinitramfs|kernel-install)' "$CALLS")" = "$(printf '%s\n' "update-initramfs -u -k $KERNEL_VERSION" "lsinitramfs $ROOT/boot/initrd.img-$KERNEL_VERSION" "kernel-install add $KERNEL_VERSION $ROOT/boot/vmlinuz-$KERNEL_VERSION $ROOT/boot/initrd.img-$KERNEL_VERSION" "update-initramfs -u -k 6.2.0-new" "kernel-install add 6.2.0-new $ROOT/boot/vmlinuz-6.2.0-new $ROOT/boot/initrd.img-6.2.0-new")"
contains "$OUTPUT" "Checking that the EDID is in the image" "checks the initrd before kernel-install takes it"
contains "$ROOT/etc/initramfs-tools/hooks/edid-virtual-monitor" "virtual-monitor.bin" "adds the EDID to initramfs-tools"
check "with a UKI, builds the newer kernel's initrd once" test "$(grep -c '^update-initramfs -u -k 6.2.0-new$' "$CALLS")" = 1
not_contains "$OUTPUT" "newer than the running one" "with a UKI, kernel-install builds the newer kernel, not the boot image step"
contains "$OUTPUT" "Done" "says Done with initramfs-tools"

debian_uki
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI with initramfs-tools and a kernel with no initrd"
called "kernel-install add 6.2.0-new $ROOT/boot/vmlinuz-6.2.0-new"

debian_uki
stub lsinitramfs 'echo lib/firmware/edid/other.bin'
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when the initrd of the running kernel has no EDID"
contains "$ERRORS" "The EDID was not found in the boot image" "says the initrd has no EDID"
check "with no EDID in the initrd, writes no /etc/kernel/cmdline" test ! -e "$ROOT/etc/kernel/cmdline"
not_called kernel-install

debian_uki
stub update-initramfs '[[ "$3" != 6.2.0-new ]] || exit 1'
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI when update-initramfs fails for another kernel"
contains "$OUTPUT" "    update-initramfs could not build the initrd of 6.2.0-new: no UKI to build." "notes the kernel whose initrd failed"
not_called "kernel-install add 6.2.0-new"
called "kernel-install add $KERNEL_VERSION $ROOT/boot/vmlinuz-$KERNEL_VERSION $ROOT/boot/initrd.img-$KERNEL_VERSION"
contains "$OUTPUT" "Done" "says Done after the initrd of another kernel failed"

# Without initramfs-tools, an initrd.img in /boot is none that the script built: kernel-install gets
# none, and builds its own
uki
stub kernel-install
mkdir -p "$ROOT/etc/kernel" "$ROOT/boot"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
: > "$ROOT/boot/initrd.img-$KERNEL_VERSION"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs in a UKI with an initrd.img in /boot and no initramfs-tools"
check "gives kernel-install no initrd without initramfs-tools" test "$(grep '^kernel-install' "$CALLS")" = "kernel-install add $KERNEL_VERSION $ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"
not_contains "$OUTPUT" "Checking that the EDID is in the image" "checks no initrd without initramfs-tools"

uki
stub mkinitcpio
mkdir -p "$ROOT/etc/mkinitcpio.d"
printf 'default_uki="/efi/EFI/Linux/arch-linux.efi"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
rm "$ROOT/usr/lib/modules/$KERNEL_VERSION/vmlinuz"
run_script "$SCRIPT" "$EDID"
status_is 0 "mkinitcpio builds the UKI with no kernel where kernel-install takes it"
called "mkinitcpio -P"

# The boot loader starts the newest kernel, which may be an update waiting for the reboot: with
# initramfs-tools or dracut, each kernel newer than the running one (as sort -V orders them) gets
# the EDID in its initrd too, after the running one's check; older kernels stay as they are.
# installed_kernels VERSION...: a folder of /usr/lib/modules and an image in /boot for each
installed_kernels() {
    local version
    mkdir -p "$ROOT/boot"
    for version in "$@"; do
        mkdir -p "$ROOT/usr/lib/modules/$version"
        : > "$ROOT/boot/vmlinuz-$version"
    done
}

# 10.0.0-new comes first in byte order but is the newest by sort -V
NEWER_KERNELS="5.15.0-old 6.2.0-new 6.0.0-old 10.0.0-new"
armbian "extraargs=cma=256M"
installed_kernels $NEWER_KERNELS
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with kernels newer than the running one (initramfs-tools)"
check "builds and checks the running initrd, then builds the newer ones, oldest first" test "$(grep -E '^(update-initramfs|lsinitramfs)' "$CALLS")" = "$(printf '%s\n' "update-initramfs -u -k $KERNEL_VERSION" "lsinitramfs $ROOT/boot/initrd.img-$KERNEL_VERSION" "update-initramfs -u -k 6.2.0-new" "update-initramfs -u -k 10.0.0-new")"
not_called "update-initramfs -u -k 5.15.0-old"
not_called "update-initramfs -u -k 6.0.0-old"
contains "$OUTPUT" "==> Adding the EDID to the boot image of kernel 10.0.0-new, newer than the running one" "says which newer kernel it builds"
not_contains "$OUTPUT" "boot image of kernel 6.0.0-old" "says nothing of an older kernel"
check "sets the parameters after the newer kernels" test "$(line '^extraargs=' "$ROOT/boot/armbianEnv.txt")" = "extraargs=cma=256M $PARAMETERS"
contains "$OUTPUT" "Done" "says Done with newer kernels"

grub "quiet"
for version in 6.0.0-old 6.2.0-new; do
    mkdir -p "$ROOT/usr/lib/modules/$version"
    : > "$ROOT/usr/lib/modules/$version/vmlinuz"
done
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a kernel newer than the running one (dracut)"
check "builds the running image, then the newer kernel's with dracut" test "$(grep '^dracut' "$CALLS")" = "$(printf '%s\n' "dracut -f --kver $KERNEL_VERSION" "dracut -f --kver 6.2.0-new")"
not_called "dracut -f --kver 6.0.0-old"

# openSUSE names the kernel Image on aarch64 and zImage on 32-bit ARM (vmlinux on ppc64le, image on
# s390x), not vmlinuz: the newer kernel gets its initrd
for name in Image zImage; do
    grub "quiet"
    mkdir -p "$ROOT/boot"
    for version in 6.0.0-old 6.2.0-new; do
        mkdir -p "$ROOT/usr/lib/modules/$version"
        : > "$ROOT/usr/lib/modules/$version/$name"
        : > "$ROOT/boot/$name-$version"
    done
    run_script "$SCRIPT" "$EDID"
    status_is 0 "installs with a newer kernel whose image is named $name"
    check "builds the running image, then the newer kernel's, with no vmlinuz but $name" test "$(grep '^dracut' "$CALLS")" = "$(printf '%s\n' "dracut -f --kver $KERNEL_VERSION" "dracut -f --kver 6.2.0-new")"
    not_contains "$OUTPUT" "No kernel image" "notes no removed kernel for a kernel named $name"
done

# A newer kernel whose build fails gets a note, and the others still get theirs
armbian "extraargs=cma=256M"
installed_kernels $NEWER_KERNELS
stub update-initramfs '[[ "$3" != 6.2.0-new ]] || { echo "update-initramfs: failed for 6.2.0-new" >&2; exit 1; }'
run_script "$SCRIPT" "$EDID"
status_is 0 "installs when the initrd of a newer kernel fails to build"
contains "$OUTPUT" "    The boot image of 6.2.0-new could not be built: that kernel may start without the virtual monitor." "notes the newer kernel whose initrd failed"
not_contains "$OUTPUT" "The boot image of 10.0.0-new could not be built" "notes no newer kernel whose initrd was built"
called "update-initramfs -u -k 10.0.0-new"
check "sets the parameters after a newer kernel failed" test "$(line '^extraargs=' "$ROOT/boot/armbianEnv.txt")" = "extraargs=cma=256M $PARAMETERS"
contains "$OUTPUT" "Done" "says Done after a newer kernel failed"

# A folder of /usr/lib/modules with no kernel image is what a removed kernel left, with files of
# others: depmod's modules.dep until Debian's purge, the modules.builtin of the linux-base package
# that Debian's headers keep, modules that DKMS built
armbian "extraargs=cma=256M"
installed_kernels 6.2.0-new
mkdir -p "$ROOT/usr/lib/modules/7.0.0-gone/updates/dkms"
: > "$ROOT/usr/lib/modules/7.0.0-gone/modules.dep"
: > "$ROOT/usr/lib/modules/7.0.0-gone/modules.builtin"
: > "$ROOT/usr/lib/modules/7.0.0-gone/updates/dkms/nvidia.ko"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with a newer folder of modules left by a removed kernel"
contains "$OUTPUT" "    No kernel image for 7.0.0-gone, neither $ROOT/usr/lib/modules/7.0.0-gone/NAME nor $ROOT/boot/NAME-7.0.0-gone, NAME being vmlinuz, Image, vmlinux, image or zImage (a removed kernel left its modules): no boot image to build." "notes the newer folder of modules with no kernel"
not_contains "$OUTPUT" "No kernel image for 6.2.0-new" "notes no installed newer kernel"
not_called "update-initramfs -u -k 7.0.0-gone"
called "update-initramfs -u -k 6.2.0-new"
contains "$OUTPUT" "Done" "says Done with a newer folder of modules left by a removed kernel"

# The running kernel's check comes first: when it fails, no newer kernel is built
armbian "extraargs=cma=256M"
installed_kernels 6.2.0-new
stub lsinitramfs
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when the running initrd lacks the EDID, with a newer kernel"
not_called "update-initramfs -u -k 6.2.0-new"

# mkinitcpio -P builds every preset: no newer kernel gets a build of its own
arch
installed_kernels 6.2.0-new
mkdir -p "$ROOT/boot/loader/entries"
printf 'title Arch Linux\nlinux /vmlinuz-linux\noptions root=UUID=abc rw\n' > "$ROOT/boot/loader/entries/arch.conf"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with mkinitcpio and a newer kernel"
check "with mkinitcpio, builds the images once" test "$(grep -c '^mkinitcpio' "$CALLS")" = 1
not_contains "$OUTPUT" "newer than the running one" "with mkinitcpio, builds no newer kernel alone"

# Debian's raspi-firmware: the newer initrd, which its hook copies to /boot/firmware, is built once,
# before update-initramfs writes cmdline.txt again
raspi_firmware
installed_kernels 6.2.0-new
run_script "$SCRIPT" "$EDID"
status_is 0 "installs on Debian's Raspberry Pi images with a newer kernel"
check "builds the running initrd, the newer one, then the running one again for cmdline.txt" test "$(grep '^update-initramfs' "$CALLS")" = "$(printf '%s\n' "update-initramfs -u -k $KERNEL_VERSION" "update-initramfs -u -k 6.2.0-new" "update-initramfs -u -k $KERNEL_VERSION")"
check "update-initramfs wrote the parameters in cmdline.txt with a newer kernel" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "console=tty0 root=/dev/mmcblk0p2 rw rootwait $PARAMETERS"

# mkinitcpio --cmdline FILE reads only FILE; --no-cmdline puts no command line in the UKI
for option in "--cmdline /etc/kernel/cmdline-arch" "--no-cmdline"; do
    uki
    # The running command line holds what the preset gave the kernel, a user's entry too
    echo "root=UUID=abc rw drm.edid_firmware=DP-2:edid/a.bin" > "$ROOT/proc/cmdline"
    stub mkinitcpio
    mkdir -p "$ROOT/etc/mkinitcpio.d" "$ROOT/etc/cmdline.d"
    printf '%s\n' 'default_uki="/efi/EFI/Linux/arch-linux.efi"' "  default_options=\"--splash /usr/share/systemd/bootctl/splash-arch.bmp $option\"" > "$ROOT/etc/mkinitcpio.d/linux.preset"
    : > "$ROOT/etc/mkinitcpio.d/other.preset"
    run_script "$SCRIPT" "$EDID"
    status_is 1 "stops on a mkinitcpio preset with $option"
    contains "$ERRORS" "A mkinitcpio preset gives the UKI a command line of its own (--cmdline or --no-cmdline in its options):" "says why it stops with $option"
    contains "$ERRORS" "    $ROOT/etc/mkinitcpio.d/linux.preset" "names the preset with $option"
    not_contains "$ERRORS" "other.preset" "names only the preset with $option"
    contains "$ERRORS" "Add to the command line that preset gives, then run mkinitcpio -P: $FIRMWARE,DP-2:edid/a.bin $VIDEO" "gives the parameters to add by hand with $option, with the user's entry of the running command line"
    check "with $option, copies no EDID" test ! -e "$ROOT/lib/firmware"
    check "with $option, writes nothing in /etc/cmdline.d" test ! -e "$ROOT/etc/cmdline.d/zz-virtual-monitor.conf"
    not_called "mkinitcpio -P"
done

uki
stub mkinitcpio
mkdir -p "$ROOT/etc/mkinitcpio.d"
printf '%s\n' 'default_uki="/efi/EFI/Linux/arch-linux.efi"' '#default_options="--cmdline /etc/kernel/cmdline-arch"' > "$ROOT/etc/mkinitcpio.d/linux.preset"
run_script "$SCRIPT" "$EDID"
status_is 0 "a commented --cmdline in a preset does not count"

uki
stub kernel-install
mkdir -p "$ROOT/etc/kernel" "$ROOT/etc/mkinitcpio.d"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
printf 'default_options="--cmdline /etc/kernel/cmdline-arch"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
run_script "$SCRIPT" "$EDID"
status_is 0 "with kernel-install building the UKI, a preset of mkinitcpio does not count"

arch
loader_entry "root=UUID=abc"
mkdir -p "$ROOT/etc/mkinitcpio.d"
printf '%s\n' 'default_uki="/efi/EFI/Linux/arch-linux.efi"' 'default_options="--cmdline /etc/kernel/cmdline-arch"' > "$ROOT/etc/mkinitcpio.d/linux.preset"
run_script "$SCRIPT" "$EDID"
status_is 0 "a preset with --cmdline does not count on a machine that did not boot a UKI"

echo "# UKI without the tool that builds it"
uki
mkdir -p "$ROOT/etc/mkinitcpio.d"
printf 'default_uki="/efi/EFI/Linux/arch-linux.efi"\n' > "$ROOT/etc/mkinitcpio.d/linux.preset"
run_script "$SCRIPT" "$EDID"
status_is 1 "a preset with a UKI but no mkinitcpio counts as a ready UKI"

uki
mkdir -p "$ROOT/etc/kernel"
printf 'layout=uki\n' > "$ROOT/etc/kernel/install.conf"
run_script "$SCRIPT" "$EDID"
status_is 1 "layout=uki without kernel-install counts as a ready UKI"

echo "# Raspberry Pi with both cmdline.txt files"
raspberry boot/firmware/cmdline.txt "root=/dev/first"
printf 'root=/dev/second\n' > "$ROOT/boot/cmdline.txt"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs with both files"
check "changes the firmware one" test "$(cat "$ROOT/boot/firmware/cmdline.txt")" = "root=/dev/first $PARAMETERS"
check "leaves /boot/cmdline.txt alone" test "$(cat "$ROOT/boot/cmdline.txt")" = "root=/dev/second"

echo "# NixOS and ostree"
# NixOS: systemd-boot entries that nixos-rebuild writes again; a user's entry in the running command line
new_case
stub uname "echo $KERNEL_VERSION"
stub dracut
mkdir -p "$ROOT/etc" "$ROOT/proc" "$ROOT/boot/loader/entries"
: > "$ROOT/etc/NIXOS"
printf 'options init=/nix/store/abc-nixos-system/init loglevel=4\n' > "$ROOT/boot/loader/entries/nixos-generation-1.conf"
echo "init=/nix/store/abc-nixos-system/init drm.edid_firmware=DP-2:edid/a.bin loglevel=4" > "$ROOT/proc/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on NixOS"
contains "$ERRORS" "This is NixOS: nixos-rebuild writes the boot entries again from its configuration. Nothing was changed." "says why it stops on NixOS"
contains "$ERRORS" "Copy the EDID next to the configuration: sudo cp $EDID /etc/nixos/virtual-monitor.bin" "says where the EDID goes on NixOS"
contains "$ERRORS" "Then add these lines to /etc/nixos/configuration.nix (the parameters into its boot.kernelParams, when it has one), run sudo nixos-rebuild boot and reboot:" "says where the lines go"
contains "$ERRORS" "  boot.kernelParams = [ \"$FIRMWARE,DP-2:edid/a.bin\" \"$VIDEO\" ];" "gives the parameters as a Nix list, with the user's entry"
contains "$ERRORS" '  hardware.firmware = [ (pkgs.runCommand "virtual-monitor-edid" { } "mkdir -p $out/lib/firmware/edid && cp ${./virtual-monitor.bin} $out/lib/firmware/edid/virtual-monitor.bin") ];' "gives the EDID as firmware of the configuration"
check "copies no EDID on NixOS" test ! -e "$ROOT/lib"
check "leaves the NixOS boot entry as it was" test "$(cat "$ROOT/boot/loader/entries/nixos-generation-1.conf")" = "options init=/nix/store/abc-nixos-system/init loglevel=4"
not_called dracut

# ostree (Fedora Silverblue): /usr read-only, GRUB and grubby
new_case
stub uname "echo $KERNEL_VERSION"
stub dracut
stub grubby
mkdir -p "$ROOT/run" "$ROOT/etc/default"
: > "$ROOT/run/ostree-booted"
printf 'GRUB_CMDLINE_LINUX="rhgb quiet"\n' > "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 1 "stops on an ostree system"
contains "$ERRORS" "This system boots an ostree deployment (Fedora Silverblue, Kinoite...): /usr is read-only, and rpm-ostree writes the boot entries. Nothing was changed." "says why it stops on ostree"
contains "$ERRORS" "Put the EDID in /etc/firmware, where the kernel looks with firmware_class.path=, add it to the boot image and set the kernel parameters, then reboot:" "says where the EDID goes on ostree"
contains "$ERRORS" "  sudo mkdir -p /etc/firmware/edid" "makes the firmware folder in /etc"
contains "$ERRORS" "  sudo cp $EDID /etc/firmware/edid/virtual-monitor.bin" "copies the EDID there"
contains "$ERRORS" "  sudo rpm-ostree initramfs-etc --track=/etc/firmware/edid/virtual-monitor.bin" "puts it in the boot image"
contains "$ERRORS" "  sudo rpm-ostree kargs --append=firmware_class.path=/etc/firmware --append=$FIRMWARE --append=$VIDEO" "appends the firmware folder and the parameters"
check "copies no EDID on ostree" test ! -e "$ROOT/lib"
check "leaves GRUB as it was on ostree" test "$(cat "$ROOT/etc/default/grub")" = 'GRUB_CMDLINE_LINUX="rhgb quiet"'
not_called dracut
not_called grubby

echo "# failures and the real machine"
new_case
run_script "$SCRIPT" "$EDID" "bad;HDMI-A-1"
status_is 1 "a connector with extra text before it is rejected"

grub "quiet"
stub dracut 'exit 1'
run_script "$SCRIPT" "$EDID"
status_is 1 "stops when the boot image fails to build"
check "leaves GRUB alone after the failure" grep -qx 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"' "$ROOT/etc/default/grub"
not_called update-grub

new_case
UNSET_ROOT=1 run_script "$SCRIPT" "$EDID" "bad connector"
status_is 1 "without ROOT, runs up to the connector check"
contains "$ERRORS" "Invalid CONNECTOR: bad connector" "without ROOT, works on /"

echo "# boot loader"
new_case
stub uname "echo $KERNEL_VERSION"
stub update-initramfs
stub lsinitramfs 'echo lib/firmware/edid/virtual-monitor.bin'
run_script "$SCRIPT" "$EDID"
status_is 1 "fails without a known boot setup"
contains "$ERRORS" "No boot setup found" "says no boot setup was found"
contains "$ERRORS" "Add to the kernel command line: $PARAMETERS" "shows the parameters to set by hand"

new_case
stub uname "echo $KERNEL_VERSION"
mkdir -p "$ROOT/proc"
echo "root=/dev/sda1 drm.edid_firmware=DP-2:edid/a.bin quiet" > "$ROOT/proc/cmdline"
run_script "$SCRIPT" "$EDID"
status_is 1 "fails without a known boot setup, a user's entry in the running command line"
contains "$ERRORS" "Add to the kernel command line: $FIRMWARE,DP-2:edid/a.bin $VIDEO" "the parameters to set by hand keep the user's entry of the running command line"

echo "# folders with the name of a file"
# systemd-boot, the last boot setup tried, with a folder where an earlier one keeps its file
loader_with_folder() {
    no_boot_image
    stub kernelstub
    stub u-boot-update
    mkdir -p "$ROOT/boot/loader/entries" "$ROOT/$1"
    printf 'linux /vmlinuz\noptions quiet\n' > "$ROOT/boot/loader/entries/linux.conf"
}

for folder in boot/armbianEnv.txt boot/firmware/cmdline.txt etc/kernelstub/configuration etc/default/grub \
    etc/default/u-boot boot/extlinux/extlinux.conf etc/kernel/cmdline sys/firmware/efi/efivars/StubInfo-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f; do
    loader_with_folder "$folder"
    run_script "$SCRIPT" "$EDID"
    status_is 0 "a folder at $folder is not that file"
    check "with a folder at $folder, sets the systemd-boot entry" grep -qx "options quiet $PARAMETERS" "$ROOT/boot/loader/entries/linux.conf"
done

# With a tool of GRUB too, a folder at /etc/default/grub is no GRUB
loader_with_folder etc/default/grub
stub update-grub
run_script "$SCRIPT" "$EDID"
status_is 0 "a folder at etc/default/grub is no GRUB, with update-grub there"
check "with a folder at etc/default/grub and update-grub, sets the systemd-boot entry" grep -qx "options quiet $PARAMETERS" "$ROOT/boot/loader/entries/linux.conf"
not_called update-grub

no_boot_image
mkdir -p "$ROOT/etc/default/grub"
run_script "$SCRIPT" "$EDID"
status_is 1 "a folder at etc/default/grub alone is no boot setup"
contains "$ERRORS" "No boot setup found" "a folder at etc/default/grub alone is no GRUB to stop on"

loader_with_folder boot/loader/entries/folder.conf
run_script "$SCRIPT" "$EDID"
status_is 0 "skips a folder among the boot entries"

no_boot_image
mkdir -p "$ROOT/boot/loader/entries/folder.conf"
run_script "$SCRIPT" "$EDID"
status_is 1 "a folder alone is no boot entry"
contains "$ERRORS" "No boot setup found" "a folder alone is no boot setup"

loader_with_folder boot/loader/entries/linux.conf.before-edid
run_script "$SCRIPT" "$EDID"
check "anything at the name of the saved original stays as it is" test -z "$(ls "$ROOT/boot/loader/entries/linux.conf.before-edid")"

new_case
mkdir -p "$CASE/edid.bin"
run_script "$SCRIPT" "$CASE/edid.bin"
status_is 1 "a folder is no EDID"
contains "$ERRORS" "edid.bin not found" "says the folder is not the EDID"

echo "# EDID of earlier versions"
armbian "extraargs=cma=256M"
mkdir -p "$ROOT/usr/lib/firmware/edid"
echo old > "$ROOT/usr/lib/firmware/edid/virtual-monitor.bin"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs over an EDID in /usr/lib/firmware"
check "removes the copy in /usr/lib/firmware, which the kernel does not read" test ! -e "$ROOT/usr/lib/firmware/edid/virtual-monitor.bin"
check "copies the EDID to /lib/firmware" cmp "$EDID" "$ROOT/lib/firmware/edid/virtual-monitor.bin"

armbian "extraargs=cma=256M"
mkdir -p "$ROOT/usr/lib/firmware/edid"
ln -s usr/lib "$ROOT/lib"
echo old > "$ROOT/usr/lib/firmware/edid/virtual-monitor.bin"
run_script "$SCRIPT" "$EDID"
status_is 0 "installs where /lib links to /usr/lib"
check "the EDID in /usr/lib is the new one, and stays" cmp "$EDID" "$ROOT/usr/lib/firmware/edid/virtual-monitor.bin"

echo "# EDID path"
armbian "extraargs=cma=256M"
run_script "$SCRIPT"
status_is 0 "no argument uses the default EDID"
check "default EDID is the project virtual-monitor.bin" cmp "$PROJECT/edid/virtual-monitor.bin" "$ROOT/lib/firmware/edid/virtual-monitor.bin"

# With an exported CDPATH holding ., cd prints the folder it finds there, and pwd prints it again
armbian "extraargs=cma=256M"
cd "$PROJECT" || exit 1
CDPATH=.:/nowhere run_script scripts/install-edid.sh
cd - > /dev/null || exit 1
status_is 0 "run by a relative path with an exported CDPATH"
check "with an exported CDPATH, the default EDID is still found next to the script" cmp "$PROJECT/edid/virtual-monitor.bin" "$ROOT/lib/firmware/edid/virtual-monitor.bin"

armbian "extraargs=cma=256M"
cd "$PROJECT" || exit 1
run_script "$SCRIPT" edid/virtual-monitor.bin
cd - > /dev/null || exit 1
status_is 0 "relative path counts from the current folder"
check "copies the EDID from the relative path" cmp "$EDID" "$ROOT/lib/firmware/edid/virtual-monitor.bin"

summary
