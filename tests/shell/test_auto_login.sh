#!/usr/bin/env bash
# Tests scripts/auto-login.sh with the system root in a temporary folder.
source "$(dirname "$0")/lib.sh"

SCRIPT="$PROJECT/scripts/auto-login.sh"

# A system whose display-manager.service points to the unit $1, with a Wayland and an X11 session
manager() {
    new_case
    mkdir -p "$ROOT/etc/systemd/system" "$ROOT/usr/share/wayland-sessions" "$ROOT/usr/share/xsessions"
    ln -s "/lib/systemd/system/$1.service" "$ROOT/etc/systemd/system/display-manager.service"
    printf '[Desktop Entry]\nName=Plasma\nExec=/usr/bin/startplasma-wayland\n' > "$ROOT/usr/share/wayland-sessions/plasma.desktop"
    printf '[Desktop Entry]\nName=Xfce\nExec=startxfce4\n' > "$ROOT/usr/share/xsessions/xfce.desktop"
    stub gpasswd
    # As the real one, groupadd adds the group to /etc/group
    stub groupadd "echo \"\$2:x:974:\" >> '$ROOT/etc/group'"
}

echo "# arguments"
manager gdm3
FAKE_UID=1000 run_script "$SCRIPT" daniel
status_is 1 "fails without root"
contains "$ERRORS" "Run with sudo." "asks for sudo"

manager gdm3
run_script "$SCRIPT"
status_is 1 "fails without a user"
contains "$ERRORS" "Give the user" "asks for the user"
not_contains "$ERRORS" "Invalid user name" "a missing user is no invalid name"

manager gdm3
run_script "$SCRIPT" 'Daniel; rm -rf /'
status_is 1 "refuses an invalid user name"
contains "$ERRORS" "Invalid user name: Daniel; rm -rf / (letters, digits, _, ., - and @, not starting with - or @)." "says the user name is invalid"
not_contains "$ERRORS" "Give the user" "an invalid name is no missing user"

manager gdm3
run_script "$SCRIPT" -daniel
status_is 1 "refuses a user name that starts with -, which gpasswd would take for an option"
contains "$ERRORS" "Invalid user name: -daniel (letters, digits, _, ., - and @, not starting with - or @)." "says a name that starts with - is invalid"

manager gdm3
run_script "$SCRIPT" @corp.example.com
status_is 1 "refuses a user name that starts with @"
contains "$ERRORS" "Invalid user name: @corp.example.com (letters, digits, _, ., - and @, not starting with - or @)." "says a name that starts with @ is invalid"

# useradd takes a name that starts with a digit or a dot, but not one of digits alone (a user number
# to id), nor . or ..
for name in 1000 . ..; do
    manager gdm3
    run_script "$SCRIPT" "$name"
    status_is 1 "refuses the user name $name"
    contains "$ERRORS" "Invalid user name: $name (all digits, . and .. are no user names)." "says the user name $name is invalid"
done

for name in 1daniel .backup2; do
    manager gdm3
    run_script "$SCRIPT" "$name"
    status_is 0 "takes the user name $name, which useradd takes"
    check "logs $name in" grep -qxF "AutomaticLogin=$name" "$ROOT/etc/gdm/custom.conf"
done

manager gdm3
run_script "$SCRIPT" daniel maybe
status_is 1 "refuses a state other than on or off"
contains "$ERRORS" "Use on or off, not maybe." "says which states it takes"

manager gdm3
FAKE_USER_EXISTS=0 run_script "$SCRIPT" ghost
status_is 1 "refuses a user that does not exist"
contains "$ERRORS" "User ghost does not exist." "names the missing user"

echo "# GDM"
manager gdm3
mkdir -p "$ROOT/etc/gdm3"
printf '# GDM configuration\n[daemon]\nWaylandEnable=true\nAutomaticLoginEnable = false\n[security]\n' > "$ROOT/etc/gdm3/custom.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns GDM auto-login on"
check "enables the automatic login under [daemon]" test "$(sed -n '/^\[daemon\]/{n;p;}' "$ROOT/etc/gdm3/custom.conf")" = "AutomaticLoginEnable=true"
check "sets the user" grep -qx "AutomaticLogin=daniel" "$ROOT/etc/gdm3/custom.conf"
check "drops the old setting" test "$(grep -c '^AutomaticLoginEnable' "$ROOT/etc/gdm3/custom.conf")" = 1
check "keeps the other settings" grep -qx "WaylandEnable=true" "$ROOT/etc/gdm3/custom.conf"
check "keeps the other sections" grep -qx "\[security\]" "$ROOT/etc/gdm3/custom.conf"
check "keeps a copy of the original" grep -qx "AutomaticLoginEnable = false" "$ROOT/etc/gdm3/custom.conf.before-auto-login"
contains "$OUTPUT" "Automatic login of daniel: on (gdm3)" "says what it does"
contains "$OUTPUT" "without a password" "warns about the open desktop"
contains "$OUTPUT" "to open it again: sudo systemctl restart display-manager" "says how to open the session again after logging out"

run_script "$SCRIPT" daniel
check "running again does not duplicate the settings" test "$(grep -c '^AutomaticLogin=' "$ROOT/etc/gdm3/custom.conf")" = 1
check "does not overwrite the copy of the original" grep -qx "AutomaticLoginEnable = false" "$ROOT/etc/gdm3/custom.conf.before-auto-login"

run_script "$SCRIPT" daniel off
status_is 0 "turns GDM auto-login off"
check "off removes the settings" test "$(grep -c '^AutomaticLogin' "$ROOT/etc/gdm3/custom.conf")" = 0
check "off keeps [daemon]" grep -qx "\[daemon\]" "$ROOT/etc/gdm3/custom.conf"
not_contains "$OUTPUT" "without a password" "off does not warn"
not_contains "$OUTPUT" "restart display-manager" "off does not mention logging out"

manager gdm
run_script "$SCRIPT" daniel
status_is 0 "creates the GDM configuration when it is missing"
check "uses /etc/gdm on distributions without gdm3" test "$(cat "$ROOT/etc/gdm/custom.conf")" = "$(printf '[daemon]\nAutomaticLoginEnable=true\nAutomaticLogin=daniel')"
check "keeps no copy of a file that did not exist" test ! -e "$ROOT/etc/gdm/custom.conf.before-auto-login"

manager gdm3
mkdir -p "$ROOT/etc/gdm3"
printf '[daemon]\nWaylandEnable=true\n' > "$ROOT/etc/gdm3/daemon.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns auto-login on with Debian's gdm3"
check "Debian's gdm3 reads daemon.conf" test "$(cat "$ROOT/etc/gdm3/daemon.conf")" = "$(printf '%s\n' '[daemon]' 'AutomaticLoginEnable=true' 'AutomaticLogin=daniel' 'WaylandEnable=true')"
check "with daemon.conf, writes no custom.conf" test ! -e "$ROOT/etc/gdm3/custom.conf"

manager gdm3
mkdir -p "$ROOT/etc/gdm3"
printf '[daemon]\n' > "$ROOT/etc/gdm3/custom.conf"
chmod 640 "$ROOT/etc/gdm3/custom.conf"
run_script "$SCRIPT" daniel
check "keeps the permissions of custom.conf" test "$(ls -l "$ROOT/etc/gdm3/custom.conf" | cut -c1-10)" = "-rw-r-----"
check "leaves no copy of the new custom.conf behind" test "$(ls -A "$ROOT/etc/gdm3")" = "$(printf '%s\n' custom.conf custom.conf.before-auto-login)"

# Debian's gdm3.service is an alias of gdm.service: systemctl enable --force gdm3 points
# display-manager.service to gdm.service, and gdm3 still reads /etc/gdm3
manager gdm
mkdir -p "$ROOT/etc/gdm3"
printf '[daemon]\n' > "$ROOT/etc/gdm3/daemon.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns auto-login on with display-manager.service pointing to gdm.service on Debian"
check "gdm.service with /etc/gdm3 edits the file Debian's gdm3 reads" test "$(cat "$ROOT/etc/gdm3/daemon.conf")" = "$(printf '%s\n' '[daemon]' 'AutomaticLoginEnable=true' 'AutomaticLogin=daniel')"
check "gdm.service with /etc/gdm3 writes nothing in /etc/gdm" test ! -e "$ROOT/etc/gdm"

echo "# SDDM"
# The value SDDM takes for KEY of [Autologin]: the last KEY= in the files it reads, every file of
# sddm.conf.d (whatever its name ends in, but no hidden one) in the order of their names, then
# sddm.conf
sddm_setting() (
    for file in "$ROOT/etc/sddm.conf.d"/* "$ROOT/etc/sddm.conf"; do
        [[ -f "$file" ]] || continue
        cat "$file"
    done | awk -v key="$1=" '/^\[/ { section = $0 } section == "[Autologin]" && index($0, key) == 1 { value = substr($0, length(key) + 1) } END { print value }'
)

# sddm_logs_in USER: SDDM logs USER in (nobody, with an empty USER)
sddm_logs_in() {
    test "$(sddm_setting User)" = "$1"
}

# sddm_starts SESSION: SDDM logs in to SESSION (to none, with an empty SESSION)
sddm_starts() {
    test "$(sddm_setting Session)" = "$1"
}

manager sddm
run_script "$SCRIPT" daniel
status_is 0 "turns SDDM auto-login on"
check "writes the user and the Wayland session" test "$(cat "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf")" = "$(printf '[Autologin]\nUser=daniel\nSession=plasma')"

run_script "$SCRIPT" daniel off
status_is 0 "turns SDDM auto-login off"
check "off removes the SDDM file" test ! -e "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf"

# SDDM reads the drop-ins packages ship in /usr/lib/sddm/sddm.conf.d first: a session chosen there
# stays, and the file stays as it is
manager sddm
mkdir -p "$ROOT/usr/lib/sddm/sddm.conf.d"
printf '%s\n' '[Autologin]' 'User=kiosk' 'Session=plasmax11' > "$ROOT/usr/lib/sddm/sddm.conf.d/vendor"
run_script "$SCRIPT" daniel
status_is 0 "turns SDDM auto-login on with the session a package chose"
check "the session of a packaged drop-in is a choice: ours sets none" test "$(cat "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf")" = "$(printf '[Autologin]\nUser=daniel')"
check "the packaged SDDM drop-in stays as it is" test "$(cat "$ROOT/usr/lib/sddm/sddm.conf.d/vendor")" = "$(printf '%s\n' '[Autologin]' 'User=kiosk' 'Session=plasmax11')"

manager sddm
printf '%s\n' '[Autologin]' '# set by [the installer]' 'Relogin=false' 'User=pi' 'Session = plasmax11' '#User=example' '[X11]' 'SessionDir=/usr/share/xsessions' > "$ROOT/etc/sddm.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns SDDM auto-login on with keys in sddm.conf"
check "drops the user of sddm.conf, which SDDM reads last, and keeps the session chosen there" test "$(cat "$ROOT/etc/sddm.conf")" = "$(printf '%s\n' '[Autologin]' '# set by [the installer]' 'Relogin=false' 'Session = plasmax11' '#User=example' '[X11]' 'SessionDir=/usr/share/xsessions')"
check "keeps a copy of sddm.conf" grep -qx 'User=pi' "$ROOT/etc/sddm.conf.before-auto-login"
check "the drop-in sets the user, and no session: the one of sddm.conf, after a comment with brackets, stays" test "$(cat "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf")" = "$(printf '[Autologin]\nUser=daniel')"

cp "$ROOT/etc/sddm.conf.before-auto-login" "$ROOT/etc/sddm.conf"
run_script "$SCRIPT" daniel off
status_is 0 "turns SDDM auto-login off with keys in sddm.conf"
check "off drops the user of sddm.conf" test "$(cat "$ROOT/etc/sddm.conf")" = "$(printf '%s\n' '[Autologin]' '# set by [the installer]' 'Relogin=false' 'Session = plasmax11' '#User=example' '[X11]' 'SessionDir=/usr/share/xsessions')"
check "off removes the SDDM drop-in with keys in sddm.conf" test ! -e "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf"

# KDE's System Settings writes the automatic login in a drop-in of its own
kde_settings() {
    manager sddm
    mkdir -p "$ROOT/etc/sddm.conf.d"
    printf '%s\n' '[Autologin]' 'Relogin=false' 'Session=plasma' 'User=alice' '[General]' 'HaltCommand=' > "$ROOT/etc/sddm.conf.d/kde_settings.conf"
    printf '%s\n' '[Theme]' 'Current=breeze' > "$ROOT/etc/sddm.conf.d/theme.conf"
    printf '%s\n' '[Theme]' 'Current=breeze' > "$ROOT/etc/sddm.conf"
}

kde_settings
run_script "$SCRIPT" daniel off
status_is 0 "turns SDDM auto-login off with KDE's kde_settings.conf"
check "off drops the user of kde_settings.conf, and keeps its session" test "$(cat "$ROOT/etc/sddm.conf.d/kde_settings.conf")" = "$(printf '%s\n' '[Autologin]' 'Relogin=false' 'Session=plasma' '[General]' 'HaltCommand=')"
check "keeps a copy of kde_settings.conf, out of the folder SDDM reads" grep -qx 'User=alice' "$ROOT/etc/sddm.conf.d.before-auto-login/kde_settings.conf"
check "keeps no copy in sddm.conf.d" test ! -e "$ROOT/etc/sddm.conf.d/kde_settings.conf.before-auto-login"
check "off, SDDM logs nobody in: the copy no longer gives it the user of kde_settings.conf" sddm_logs_in ""
check "leaves a drop-in without a user untouched" test ! -e "$ROOT/etc/sddm.conf.d.before-auto-login/theme.conf"
check "leaves an sddm.conf without a user untouched" test ! -e "$ROOT/etc/sddm.conf.before-auto-login"

kde_settings
run_script "$SCRIPT" daniel
status_is 0 "turns SDDM auto-login on with KDE's kde_settings.conf"
check "on drops the user of kde_settings.conf too" test "$(grep -c '^User=' "$ROOT/etc/sddm.conf.d/kde_settings.conf")" = 0
check "on, our drop-in logs the user in" grep -qx 'User=daniel' "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf"
check "on, the session of kde_settings.conf stays, and our drop-in, read after it, sets none" test "$(cat "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf")" = "$(printf '[Autologin]\nUser=daniel')"
check "on keeps the session of kde_settings.conf" grep -qx 'Session=plasma' "$ROOT/etc/sddm.conf.d/kde_settings.conf"
check "on, SDDM logs in the user of our drop-in" sddm_logs_in daniel

kde_settings
run_script "$SCRIPT" daniel off
run_script "$SCRIPT" daniel off
status_is 0 "turns SDDM auto-login off twice with KDE's kde_settings.conf"
check "the second run keeps the copy of the original" grep -qx 'User=alice' "$ROOT/etc/sddm.conf.d.before-auto-login/kde_settings.conf"

# A drop-in that sorts after ours: its copy, read after ours, would log its user in
manager sddm
mkdir -p "$ROOT/etc/sddm.conf.d"
printf '%s\n' '[Autologin]' 'User=bob' > "$ROOT/etc/sddm.conf.d/zz-autologin.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns SDDM auto-login on with a drop-in that sorts after ours"
check "on, SDDM logs in our user, not the one of a drop-in read after ours" sddm_logs_in daniel
check "the copy of a drop-in read after ours keeps its user" grep -qx 'User=bob' "$ROOT/etc/sddm.conf.d.before-auto-login/zz-autologin.conf"

# SDDM reads a drop-in whatever its name ends in
manager sddm
mkdir -p "$ROOT/etc/sddm.conf.d"
printf '%s\n' '[Autologin]' 'User=bob' 'Session=plasmax11' > "$ROOT/etc/sddm.conf.d/autologin"
run_script "$SCRIPT" daniel off
status_is 0 "turns SDDM auto-login off with a drop-in without .conf"
check "off drops the user of a drop-in without .conf" test "$(cat "$ROOT/etc/sddm.conf.d/autologin")" = "$(printf '%s\n' '[Autologin]' 'Session=plasmax11')"
check "off with a drop-in without .conf, SDDM logs nobody in" sddm_logs_in ""

manager sddm
mkdir -p "$ROOT/etc/sddm.conf.d"
printf '%s\n' '[Autologin]' 'User=bob' 'Session=plasmax11' > "$ROOT/etc/sddm.conf.d/zz-autologin"
run_script "$SCRIPT" daniel
status_is 0 "turns SDDM auto-login on with a drop-in without .conf"
check "on with a drop-in without .conf, SDDM logs in our user" sddm_logs_in daniel
check "the session of a drop-in without .conf is a choice: ours sets none" test "$(cat "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf")" = "$(printf '[Autologin]\nUser=daniel')"

# With the automatic login off, KDE's System Settings leaves the keys empty
manager sddm
mkdir -p "$ROOT/etc/sddm.conf.d"
printf '%s\n' '[Autologin]' 'Relogin=false' 'Session=' 'User=' '#Session=example' > "$ROOT/etc/sddm.conf.d/kde_settings.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns SDDM auto-login on with KDE's kde_settings.conf left empty"
check "an empty or commented session is no choice: the drop-in sets the first one" test "$(cat "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf")" = "$(printf '[Autologin]\nUser=daniel\nSession=plasma')"
check "the empty session and user leave kde_settings.conf, the comment stays" test "$(cat "$ROOT/etc/sddm.conf.d/kde_settings.conf")" = "$(printf '%s\n' '[Autologin]' 'Relogin=false' '#Session=example')"

# Older KDE System Settings and some distributions leave Session= empty in sddm.conf, which SDDM
# reads after our drop-in: the empty value would win, and SDDM would find no session to log in to
manager sddm
printf '%s\n' '[Autologin]' 'Relogin=false' 'Session= ' 'User=' '[X11]' 'SessionDir=/usr/share/xsessions' > "$ROOT/etc/sddm.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns SDDM auto-login on with an empty session in sddm.conf"
check "the empty session leaves sddm.conf" test "$(cat "$ROOT/etc/sddm.conf")" = "$(printf '%s\n' '[Autologin]' 'Relogin=false' '[X11]' 'SessionDir=/usr/share/xsessions')"
check "keeps a copy of sddm.conf with its empty session" grep -qx 'Session= ' "$ROOT/etc/sddm.conf.before-auto-login"
check "with an empty session in sddm.conf, SDDM logs in our user" sddm_logs_in daniel
check "with an empty session in sddm.conf, SDDM starts the session of our drop-in" sddm_starts plasma

manager sddm
mkdir -p "$ROOT/etc/sddm.conf.d"
printf '%s\n' '[Autologin]' 'Session=' > "$ROOT/etc/sddm.conf.d/zz-autologin.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns SDDM auto-login on with an empty session in a drop-in that sorts after ours"
check "with an empty session in a drop-in read after ours, SDDM starts the session of ours" sddm_starts plasma
check "the copy of that drop-in keeps its empty session" grep -qx 'Session=' "$ROOT/etc/sddm.conf.d.before-auto-login/zz-autologin.conf"

# A run cut between writing the new file and moving it over the old one leaves the new file behind
kde_settings
stub mv 'exit 1'
run_script "$SCRIPT" daniel off
status_is 1 "stops when moving the new file fails"
check "the new file a cut run leaves is hidden, next to the old one" grep -qx 'Relogin=false' "$ROOT/etc/sddm.conf.d/.kde_settings.conf.virtual-monitor-new"
check "a cut run leaves SDDM only the files it had to read" test "$(ls "$ROOT/etc/sddm.conf.d")" = "$(printf '%s\n' kde_settings.conf theme.conf)"
check "after a cut run, SDDM reads kde_settings.conf as it was" sddm_logs_in alice

manager sddm
rm "$ROOT/usr/share/wayland-sessions/plasma.desktop" "$ROOT/usr/share/xsessions/xfce.desktop"
run_script "$SCRIPT" daniel
status_is 0 "turns SDDM auto-login on without sessions"
check "without sessions, the drop-in sets only the user" test "$(cat "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf")" = "$(printf '[Autologin]\nUser=daniel')"

echo "# LightDM"
manager lightdm
rm "$ROOT/usr/share/wayland-sessions/plasma.desktop"
run_script "$SCRIPT" daniel
status_is 0 "turns LightDM auto-login on"
check "writes the user, no delay and the X11 session" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf")" = "$(printf '[Seat:*]\nautologin-user=daniel\nautologin-user-timeout=0\nautologin-session=xfce')"
not_called gpasswd

manager lightdm
rm "$ROOT/usr/share/wayland-sessions/plasma.desktop" "$ROOT/usr/share/xsessions/xfce.desktop"
printf 'root:x:0:\nautologin:x:975:\n' > "$ROOT/etc/group"
run_script "$SCRIPT" daniel
status_is 0 "LightDM without sessions"
check "without sessions, the LightDM file sets only the user and no delay" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf")" = "$(printf '[Seat:*]\nautologin-user=daniel\nautologin-user-timeout=0')"
not_contains "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf" "autologin-session" "leaves the session to LightDM"
called "gpasswd -a daniel autologin"

run_script "$SCRIPT" daniel off
status_is 0 "turns LightDM auto-login off"
check "off removes the LightDM file" test ! -e "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf"

# Arch's LightDM asks for the autologin group in its PAM service, and nothing creates the group
arch_lightdm() {
    manager lightdm
    mkdir -p "$ROOT/etc/pam.d"
    printf '%s\n' '#%PAM-1.0' "auth        $1" 'auth        required    pam_unix.so' > "$ROOT/etc/pam.d/lightdm-autologin"
    printf 'root:x:0:\n' > "$ROOT/etc/group"
}

arch_lightdm '[success=1 default=ignore]  pam_succeed_if.so user ingroup autologin'
run_script "$SCRIPT" daniel
status_is 0 "turns LightDM auto-login on with Arch's PAM service"
called "groupadd -r autologin"
called "gpasswd -a daniel autologin"
check "creates the group before the user joins it" test "$(grep -E '^(groupadd|gpasswd) ' "$CALLS")" = "$(printf '%s\n' 'groupadd -r autologin' 'gpasswd -a daniel autologin')"

arch_lightdm 'required pam_succeed_if.so user ingroup autologin'
printf 'autologin:x:975:\n' >> "$ROOT/etc/group"
run_script "$SCRIPT" daniel
status_is 0 "turns LightDM auto-login on with Arch's PAM service and the group there"
not_called groupadd
called "gpasswd -a daniel autologin"

arch_lightdm 'required pam_succeed_if.so user ingroup autologin-users'
run_script "$SCRIPT" daniel
not_called groupadd

for line in '#[success=1 default=ignore] pam_succeed_if.so user ingroup autologin' 'requisite pam_succeed_if.so user notingroup autologin'; do
    manager lightdm
    mkdir -p "$ROOT/etc/pam.d"
    printf '%s\n' "$line" > "$ROOT/etc/pam.d/lightdm-autologin"
    run_script "$SCRIPT" daniel
    status_is 0 "LightDM with a PAM service that does not ask for the group: $line"
    not_called groupadd
    not_called gpasswd
done

arch_lightdm 'required pam_succeed_if.so user ingroup autologin'
stub groupadd 'exit 1'
run_script "$SCRIPT" daniel
status_is 1 "stops when creating the autologin group fails"
not_called gpasswd

manager lightdm
mkdir -p "$ROOT/etc/lightdm"
printf '%s\n' '[LightDM]' '[Seat:*]' 'greeter-session=pi-greeter' 'user-session=LXDE-pi-x' '#autologin-user=' 'autologin-user=pi' 'autologin-user-timeout=0' 'autologin-session=LXDE-pi-x' '[XDMCPServer]' 'enabled=false' > "$ROOT/etc/lightdm/lightdm.conf"
run_script "$SCRIPT" daniel off
status_is 0 "turns LightDM auto-login off with raspi-config's lightdm.conf"
check "drops the user of lightdm.conf, which LightDM reads last, and keeps the session chosen there and the timeout" test "$(cat "$ROOT/etc/lightdm/lightdm.conf")" = "$(printf '%s\n' '[LightDM]' '[Seat:*]' 'greeter-session=pi-greeter' 'user-session=LXDE-pi-x' '#autologin-user=' 'autologin-user-timeout=0' 'autologin-session=LXDE-pi-x' '[XDMCPServer]' 'enabled=false')"
check "keeps a copy of lightdm.conf" grep -qx 'autologin-user=pi' "$ROOT/etc/lightdm/lightdm.conf.before-auto-login"

# A lightdm.conf that links to the distribution's file stays a link: the file it leads to changes
manager lightdm
mkdir -p "$ROOT/etc/lightdm" "$ROOT/opt/vendor"
printf '%s\n' '[Seat:*]' 'autologin-user=pi' 'greeter-hide-users=false' > "$ROOT/opt/vendor/lightdm.conf"
ln -s "$ROOT/opt/vendor/lightdm.conf" "$ROOT/opt/vendor/link.conf"
ln -s ../../opt/vendor/link.conf "$ROOT/etc/lightdm/lightdm.conf"
run_script "$SCRIPT" daniel off
status_is 0 "turns LightDM auto-login off with lightdm.conf linked to another file"
check "lightdm.conf stays a link" test -L "$ROOT/etc/lightdm/lightdm.conf"
check "the link stays a link to the next one" test -L "$ROOT/opt/vendor/link.conf"
check "the user leaves the file the links lead to, through a relative link and an absolute one" test "$(cat "$ROOT/opt/vendor/lightdm.conf")" = "$(printf '%s\n' '[Seat:*]' 'greeter-hide-users=false')"
check "keeps a copy of what the link read" grep -qx 'autologin-user=pi' "$ROOT/etc/lightdm/lightdm.conf.before-auto-login"
check "leaves no new file behind next to the linked file" test "$(ls -A "$ROOT/opt/vendor")" = "$(printf '%s\n' lightdm.conf link.conf)"

# LightDM reads the drop-ins of /etc/xdg/lightdm/lightdm.conf.d too, before those of /etc/lightdm
manager lightdm
mkdir -p "$ROOT/etc/xdg/lightdm/lightdm.conf.d"
printf '%s\n' '[Seat:*]' 'autologin-user=pi' 'autologin-session=LXDE-pi-x' > "$ROOT/etc/xdg/lightdm/lightdm.conf.d/50-pi.conf"
run_script "$SCRIPT" daniel off
status_is 0 "turns LightDM auto-login off with the user in /etc/xdg/lightdm/lightdm.conf.d"
check "off drops the user of a drop-in in /etc/xdg, and keeps its session" test "$(cat "$ROOT/etc/xdg/lightdm/lightdm.conf.d/50-pi.conf")" = "$(printf '%s\n' '[Seat:*]' 'autologin-session=LXDE-pi-x')"
check "keeps a copy of the drop-in in /etc/xdg" grep -qx 'autologin-user=pi' "$ROOT/etc/xdg/lightdm/lightdm.conf.d/50-pi.conf.before-auto-login"

cp "$ROOT/etc/xdg/lightdm/lightdm.conf.d/50-pi.conf.before-auto-login" "$ROOT/etc/xdg/lightdm/lightdm.conf.d/50-pi.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns LightDM auto-login on with a session in /etc/xdg/lightdm/lightdm.conf.d"
check "the session of a drop-in in /etc/xdg is a choice: ours sets none" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf")" = "$(printf '[Seat:*]\nautologin-user=daniel\nautologin-user-timeout=0')"

# autologin-user-timeout= is no user to log in
manager lightdm
mkdir -p "$ROOT/etc/lightdm/lightdm.conf.d"
printf '%s\n' '[Seat:*]' 'autologin-user-timeout=5' 'greeter-hide-users=false' > "$ROOT/etc/lightdm/lightdm.conf.d/10-mine.conf"
run_script "$SCRIPT" daniel off
status_is 0 "turns LightDM auto-login off with only autologin-user-timeout in a drop-in"
check "leaves a drop-in with only autologin-user-timeout untouched" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/10-mine.conf")" = "$(printf '%s\n' '[Seat:*]' 'autologin-user-timeout=5' 'greeter-hide-users=false')"
check "keeps no copy of a drop-in with only autologin-user-timeout" test ! -e "$ROOT/etc/lightdm/lightdm.conf.d/10-mine.conf.before-auto-login"

manager lightdm
rm "$ROOT/usr/share/wayland-sessions/plasma.desktop" "$ROOT/usr/share/xsessions/xfce.desktop"
: > "$ROOT/usr/share/wayland-sessions/LXDE-pi-labwc.desktop"
: > "$ROOT/usr/share/xsessions/LXDE-pi-x.desktop"
mkdir -p "$ROOT/etc/lightdm"
printf '%s\n' '[Seat:*]' 'greeter-session=pi-greeter' 'user-session=LXDE-pi-x' 'autologin-user=pi' 'autologin-session=LXDE-pi-x' > "$ROOT/etc/lightdm/lightdm.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns LightDM auto-login on with Raspberry Pi OS set to X11"
check "the X11 session chosen in lightdm.conf stays" test "$(cat "$ROOT/etc/lightdm/lightdm.conf")" = "$(printf '%s\n' '[Seat:*]' 'greeter-session=pi-greeter' 'user-session=LXDE-pi-x' 'autologin-session=LXDE-pi-x')"
check "the drop-in logs the user in, and sets no session" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf")" = "$(printf '[Seat:*]\nautologin-user=daniel\nautologin-user-timeout=0')"

# install-xfce.sh logs in to XFCE with a drop-in that sorts before ours
manager lightdm
mkdir -p "$ROOT/etc/lightdm/lightdm.conf.d"
printf '%s\n' '[Seat:*]' 'autologin-user=daniel' 'autologin-user-timeout=0' 'autologin-session=xfce' 'user-session=xfce' > "$ROOT/etc/lightdm/lightdm.conf.d/50-autologin-xfce.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns LightDM auto-login on after install-xfce.sh"
check "the XFCE session of install-xfce.sh's drop-in stays" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/50-autologin-xfce.conf")" = "$(printf '%s\n' '[Seat:*]' 'autologin-user-timeout=0' 'autologin-session=xfce' 'user-session=xfce')"
check "our drop-in, read after it, sets no session, not even with a Wayland session installed" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf")" = "$(printf '[Seat:*]\nautologin-user=daniel\nautologin-user-timeout=0')"

manager lightdm
mkdir -p "$ROOT/etc/lightdm/lightdm.conf.d"
printf '%s\n' '[SeatDefaults]' 'autologin-session=LXDE-pi-x' > "$ROOT/etc/lightdm/lightdm.conf.d/10-old.conf"
run_script "$SCRIPT" daniel
check "an autologin-session in the old [SeatDefaults] counts too" test "$(grep -c '^autologin-session' "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf")" = 0

manager lightdm
mkdir -p "$ROOT/etc/lightdm"
printf '%s\n' '[Seat:*]' 'user-session=ubuntu' > "$ROOT/etc/lightdm/lightdm.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns LightDM auto-login on with the user-session set in lightdm.conf"
check "LightDM logs in to the user-session, so the drop-in sets no session" test "$(grep -c '^autologin-session' "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf")" = 0

# Xubuntu's package chooses its session in /usr/share/lightdm/lightdm.conf.d, which LightDM reads
# first: with GNOME installed too, ours must not log in to GNOME
manager lightdm
mkdir -p "$ROOT/usr/share/lightdm/lightdm.conf.d"
printf '%s\n' '[Seat:*]' 'user-session=xubuntu' > "$ROOT/usr/share/lightdm/lightdm.conf.d/60-xubuntu.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns LightDM auto-login on with the session a package chose"
check "the session of a packaged drop-in is a choice: ours sets none" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf")" = "$(printf '[Seat:*]\nautologin-user=daniel\nautologin-user-timeout=0')"
check "the packaged drop-in stays as it is" test "$(cat "$ROOT/usr/share/lightdm/lightdm.conf.d/60-xubuntu.conf")" = "$(printf '%s\n' '[Seat:*]' 'user-session=xubuntu')"

printf '%s\n' '[Seat:*]' 'autologin-user=pi' 'user-session=xubuntu' > "$ROOT/usr/share/lightdm/lightdm.conf.d/60-xubuntu.conf"
run_script "$SCRIPT" daniel off
status_is 0 "turns LightDM auto-login off with a user in a packaged drop-in"
check "off leaves a packaged drop-in as it is" test "$(cat "$ROOT/usr/share/lightdm/lightdm.conf.d/60-xubuntu.conf")" = "$(printf '%s\n' '[Seat:*]' 'autologin-user=pi' 'user-session=xubuntu')"
check "and keeps no copy of it" test ! -e "$ROOT/usr/share/lightdm/lightdm.conf.d/60-xubuntu.conf.before-auto-login"

manager lightdm
mkdir -p "$ROOT/etc/lightdm/lightdm.conf.d"
printf '%s\n' '[Seat:*]' 'greeter-session=pi-greeter' '#autologin-session=LXDE-pi-x' 'user-session=' > "$ROOT/etc/lightdm/lightdm.conf.d/50-pi.conf"
run_script "$SCRIPT" daniel
check "an empty or commented session is no choice: the drop-in sets the first one" grep -qx 'autologin-session=plasma' "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf"

# LightDM reads lightdm.conf after the drop-ins and takes an empty autologin-session as the name
# of the session to start, which it does not find: the empty value goes
manager lightdm
mkdir -p "$ROOT/etc/lightdm/lightdm.conf.d"
printf '%s\n' '[Seat:*]' 'user-session=' '#autologin-session=' 'autologin-session = ' > "$ROOT/etc/lightdm/lightdm.conf"
printf '%s\n' '[Seat:*]' 'autologin-session=' > "$ROOT/etc/lightdm/lightdm.conf.d/70-later.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns LightDM auto-login on with an empty autologin-session"
check "the empty autologin-session leaves lightdm.conf, the rest stays" test "$(cat "$ROOT/etc/lightdm/lightdm.conf")" = "$(printf '%s\n' '[Seat:*]' 'user-session=' '#autologin-session=')"
check "the empty autologin-session leaves a drop-in read after ours" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/70-later.conf")" = '[Seat:*]'
check "keeps a copy of lightdm.conf with its empty autologin-session" grep -qx 'autologin-session = ' "$ROOT/etc/lightdm/lightdm.conf.before-auto-login"
check "with only empty sessions, the drop-in sets the first one" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf")" = "$(printf '[Seat:*]\nautologin-user=daniel\nautologin-user-timeout=0\nautologin-session=plasma')"

manager lightdm
mkdir -p "$ROOT/etc/lightdm/lightdm.conf.d"
printf '%s\n' '[Seat:*]' 'autologin-user=pi' 'autologin-user-timeout=5' 'autologin-session=LXDE-pi-x' > "$ROOT/etc/lightdm/lightdm.conf.d/50-pi.conf"
run_script "$SCRIPT" daniel off
status_is 0 "turns LightDM auto-login off with the user in another drop-in"
check "off drops the user of the other drop-in, and keeps its timeout and session" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/50-pi.conf")" = "$(printf '%s\n' '[Seat:*]' 'autologin-user-timeout=5' 'autologin-session=LXDE-pi-x')"

# LightDM reads only the drop-ins that end in .conf
manager lightdm
mkdir -p "$ROOT/etc/lightdm/lightdm.conf.d"
printf '%s\n' '[Seat:*]' 'autologin-user=pi' 'autologin-session=LXDE-pi-x' > "$ROOT/etc/lightdm/lightdm.conf.d/50-pi.conf.old"
run_script "$SCRIPT" daniel
status_is 0 "turns LightDM auto-login on with a file without .conf in its folder"
check "leaves a file LightDM does not read untouched" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/50-pi.conf.old")" = "$(printf '%s\n' '[Seat:*]' 'autologin-user=pi' 'autologin-session=LXDE-pi-x')"
check "keeps no copy of a file LightDM does not read" test ! -e "$ROOT/etc/lightdm/lightdm.conf.d/50-pi.conf.old.before-auto-login"
check "the session of a file LightDM does not read is no choice: the drop-in sets the first one" grep -qx 'autologin-session=plasma' "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf"

echo "# greetd (COSMIC)"
manager cosmic-greeter
mkdir -p "$ROOT/etc/greetd"
printf '[terminal]\nvt = 1\n\n[general]\nservice = "cosmic-greeter"\n\n[default_session]\ncommand = "cosmic-comp cosmic-greeter"\nuser = "cosmic-greeter"\n' > "$ROOT/etc/greetd/cosmic-greeter.toml"
echo "old" > "$ROOT/etc/greetd/config.toml"
mkdir -p "$ROOT/etc/pam.d"
printf 'auth required pam_unix.so\nsession required pam_limits.so\nsession required pam_env.so readenv=1\n@include common-session\n' > "$ROOT/etc/pam.d/cosmic-greeter"
stub start-cosmic
run_script "$SCRIPT" daniel
status_is 0 "turns greetd auto-login on"
check "marks the session as graphical before the first session line of the greeter's PAM service" test "$(cat "$ROOT/etc/pam.d/cosmic-greeter")" = "$(printf '%s\n' 'auth required pam_unix.so' 'session optional pam_env.so readenv=0 conffile=/etc/security/virtual-monitor-session.conf' 'session required pam_limits.so' 'session required pam_env.so readenv=1' '@include common-session')"
check "COSMIC is a Wayland session" test "$(cat "$ROOT/etc/security/virtual-monitor-session.conf")" = "XDG_SESSION_TYPE OVERRIDE=wayland"
check "the greetd file is the old one with the automatic session after a blank line" test "$(cat "$ROOT/etc/greetd/cosmic-greeter.toml")" = "$(printf '%s\n' '[terminal]' 'vt = 1' '' '[general]' 'service = "cosmic-greeter"' '' '[default_session]' 'command = "cosmic-comp cosmic-greeter"' 'user = "cosmic-greeter"' '' '[initial_session]' 'command = "start-cosmic"' 'user = "daniel"')"
check "keeps a copy of the PAM service" test "$(grep -c virtual-monitor "$ROOT/etc/pam.d/cosmic-greeter.before-auto-login")" = 0
check "adds the automatic session with COSMIC" test "$(tail -n 3 "$ROOT/etc/greetd/cosmic-greeter.toml")" = "$(printf '[initial_session]\ncommand = "start-cosmic"\nuser = "daniel"')"
check "keeps the greeter session" grep -qx 'user = "cosmic-greeter"' "$ROOT/etc/greetd/cosmic-greeter.toml"
check "keeps a copy of the greetd file" test "$(grep -c initial_session "$ROOT/etc/greetd/cosmic-greeter.toml.before-auto-login")" = 0
check "cosmic-greeter edits the COSMIC file, not config.toml" grep -qx "old" "$ROOT/etc/greetd/config.toml"
contains "$OUTPUT" "to open it again: sudo rm -f /run/greetd.run && sudo systemctl restart display-manager" "greetd opens the session again only without its runfile"

run_script "$SCRIPT" daniel
check "running again keeps one automatic session" test "$(grep -c '^\[initial_session\]' "$ROOT/etc/greetd/cosmic-greeter.toml")" = 1
check "running again keeps one PAM line" test "$(grep -c virtual-monitor-session "$ROOT/etc/pam.d/cosmic-greeter")" = 1

run_script "$SCRIPT" daniel off
status_is 0 "turns greetd auto-login off"
not_contains "$ROOT/etc/greetd/cosmic-greeter.toml" "initial_session" "off removes the automatic session"
check "off keeps the rest" grep -qx "\[default_session\]" "$ROOT/etc/greetd/cosmic-greeter.toml"
check "off removes the PAM line" test "$(cat "$ROOT/etc/pam.d/cosmic-greeter")" = "$(cat "$ROOT/etc/pam.d/cosmic-greeter.before-auto-login")"
check "off removes the session type file" test ! -e "$ROOT/etc/security/virtual-monitor-session.conf"

manager greetd
mkdir -p "$ROOT/etc/greetd"
printf '[default_session]\ncommand = "agreety"\n# [initial_session] logs in once per boot\n\n[initial_session]\ncommand = "old [session]"\nuser = "someone"\n[terminal] # comes after [initial_session]\nvt = 2\n' > "$ROOT/etc/greetd/config.toml"
printf '[Desktop Entry]\nName=Plasma\nTryExec=/usr/bin/plasma-check\nExec=/usr/bin/startplasma-wayland\n\n[Desktop Action Safe]\nExec=/usr/bin/startplasma-safe\n' > "$ROOT/usr/share/wayland-sessions/plasma.desktop"
run_script "$SCRIPT" daniel
status_is 0 "greetd without COSMIC uses the first session"
check "replaces the old automatic session" test "$(grep -c 'someone' "$ROOT/etc/greetd/config.toml")" = 0
check "drops the old command, which has brackets" test "$(grep -c 'old \[session\]' "$ROOT/etc/greetd/config.toml")" = 0
check "keeps a comment that names the table" grep -qx "# \[initial_session\] logs in once per boot" "$ROOT/etc/greetd/config.toml"
check "the automatic session runs the one Exec line of the entry, not TryExec or an action" test "$(sed -n '/^\[initial_session\]/,$p' "$ROOT/etc/greetd/config.toml")" = "$(printf '%s\n' '[initial_session]' 'command = "/usr/bin/startplasma-wayland"' 'user = "daniel"')"
check "keeps the table after the old session" grep -qx "vt = 2" "$ROOT/etc/greetd/config.toml"
check "runs the Exec of the Wayland session" grep -qx 'command = "/usr/bin/startplasma-wayland"' "$ROOT/etc/greetd/config.toml"
contains "$OUTPUT" "no $ROOT/etc/pam.d/greetd" "without the PAM service of greetd, says the type stays"

manager greetd
mkdir -p "$ROOT/etc/greetd"
echo '[default_session]' > "$ROOT/etc/greetd/config.toml"
echo '[default_session]' > "$ROOT/etc/greetd/cosmic-greeter.toml"
run_script "$SCRIPT" daniel
status_is 0 "greetd.service with the COSMIC file installed too"
check "greetd.service edits config.toml, which it reads" grep -qx '\[initial_session\]' "$ROOT/etc/greetd/config.toml"
check "greetd.service leaves cosmic-greeter.toml alone" test "$(cat "$ROOT/etc/greetd/cosmic-greeter.toml")" = '[default_session]'

manager greetd
mkdir -p "$ROOT/etc/greetd" "$ROOT/etc/pam.d"
printf '[terminal] # not [general]\nrunfile = "/run/terminal.run"\n\n[general]\n#runfile = "/run/commented.run"\n# the runfile makes greetd skip [initial_session]\nrunfile = "/var/run/greetd-custom.run"\n\n[default_session]\n' > "$ROOT/etc/greetd/config.toml"
printf '#%%PAM-1.0\nauth include system-login\n# session lines follow\nsession include system-login\n' > "$ROOT/etc/pam.d/greetd"
run_script "$SCRIPT" daniel
status_is 0 "greetd with a runfile of its own"
check "without pam_env, the line goes before the first session line" test "$(cat "$ROOT/etc/pam.d/greetd")" = "$(printf '%s\n' '#%PAM-1.0' 'auth include system-login' '# session lines follow' 'session optional pam_env.so readenv=0 conffile=/etc/security/virtual-monitor-session.conf' 'session include system-login')"
check "the Wayland session, chosen over the X11 one, is marked wayland" test "$(cat "$ROOT/etc/security/virtual-monitor-session.conf")" = "XDG_SESSION_TYPE OVERRIDE=wayland"
contains "$OUTPUT" "sudo rm -f /var/run/greetd-custom.run &&" "uses the runfile set in the configuration"

# TOML strings take single quotes too
manager greetd
mkdir -p "$ROOT/etc/greetd" "$ROOT/etc/pam.d"
printf "%s\n" '[general]' "service = 'greetd-auto'" "runfile = '/run/greetd-auto.run'" '[default_session]' 'command = "agreety"' > "$ROOT/etc/greetd/config.toml"
printf 'session include login\n' > "$ROOT/etc/pam.d/greetd-auto"
printf 'session include login\n' > "$ROOT/etc/pam.d/greetd"
run_script "$SCRIPT" daniel
status_is 0 "greetd with single-quoted settings"
check "marks the session graphical in the single-quoted PAM service" grep -q virtual-monitor-session "$ROOT/etc/pam.d/greetd-auto"
check "leaves the default PAM service alone" test "$(cat "$ROOT/etc/pam.d/greetd")" = 'session include login'
contains "$OUTPUT" "sudo rm -f /run/greetd-auto.run &&" "uses the single-quoted runfile"

# greetd starts no X server, so the Exec line of an X11 session fails at login
manager greetd
mkdir -p "$ROOT/etc/greetd" "$ROOT/etc/pam.d"
echo '[default_session]' > "$ROOT/etc/greetd/config.toml"
printf 'session include system-login\n' > "$ROOT/etc/pam.d/greetd"
rm "$ROOT/usr/share/wayland-sessions/plasma.desktop"
run_script "$SCRIPT" daniel
status_is 1 "greetd with only an X11 session refuses it"
contains "$ERRORS" "greetd starts no X server, so it cannot open an X11 session (LightDM, SDDM and GDM can)." "says why, and which display managers open it"
check "refuses before touching the greetd configuration" test "$(cat "$ROOT/etc/greetd/config.toml")" = '[default_session]'
check "refuses before touching PAM" test "$(cat "$ROOT/etc/pam.d/greetd")" = 'session include system-login'
check "refuses before writing the session type" test ! -e "$ROOT/etc/security/virtual-monitor-session.conf"

run_script "$SCRIPT" daniel off
status_is 0 "greetd with only an X11 session still turns auto-login off"

manager greetd
mkdir -p "$ROOT/etc/greetd" "$ROOT/etc/pam.d"
echo '[default_session]' > "$ROOT/etc/greetd/config.toml"
printf 'auth required pam_unix.so\n' > "$ROOT/etc/pam.d/greetd"
run_script "$SCRIPT" daniel
check "without session lines, the line goes at the end" test "$(tail -n 1 "$ROOT/etc/pam.d/greetd")" = "session optional pam_env.so readenv=0 conffile=/etc/security/virtual-monitor-session.conf"

manager greetd
mkdir -p "$ROOT/etc/greetd"
echo '[default_session]' > "$ROOT/etc/greetd/config.toml"
rm "$ROOT/usr/share/wayland-sessions/plasma.desktop" "$ROOT/usr/share/xsessions/xfce.desktop"
run_script "$SCRIPT" daniel
status_is 1 "greetd without any session fails"
contains "$ERRORS" "No Wayland session found for greetd to start" "says there is no session"
check "fails before touching PAM" test ! -e "$ROOT/etc/security/virtual-monitor-session.conf"
check "fails before touching the greetd configuration" test ! -e "$ROOT/etc/greetd/config.toml.before-auto-login"

manager greetd
run_script "$SCRIPT" daniel
status_is 1 "greetd without configuration fails"
contains "$ERRORS" "greetd has no configuration" "says the configuration is missing"

manager greetd
mkdir -p "$ROOT/etc/greetd" "$ROOT/etc/pam.d"
echo '[default_session]' > "$ROOT/etc/greetd/config.toml"
printf 'session include system-login\n' > "$ROOT/etc/pam.d/greetd"
chmod 640 "$ROOT/etc/pam.d/greetd"
printf '[Desktop Entry]\nName=Plasma\nExec=env GREETING="hi \\there" startplasma-wayland\n' > "$ROOT/usr/share/wayland-sessions/plasma.desktop"
run_script "$SCRIPT" daniel
status_is 0 "greetd with quotes and a backslash in the session command"
check "escapes the quotes and the backslash for TOML" grep -qxF 'command = "env GREETING=\"hi \\there\" startplasma-wayland"' "$ROOT/etc/greetd/config.toml"
check "keeps the permissions of the PAM service" test "$(ls -l "$ROOT/etc/pam.d/greetd" | cut -c1-10)" = "-rw-r-----"

echo "# commented and look-alike lines"
manager gdm3
mkdir -p "$ROOT/etc/gdm3"
printf '[daemon]\n# Enabling automatic login\n#  AutomaticLoginEnable = true\n#  AutomaticLogin = user1\n' > "$ROOT/etc/gdm3/custom.conf"
run_script "$SCRIPT" daniel
check "keeps the commented GDM examples" test "$(cat "$ROOT/etc/gdm3/custom.conf")" = "$(printf '%s\n' '[daemon]' 'AutomaticLoginEnable=true' 'AutomaticLogin=daniel' '# Enabling automatic login' '#  AutomaticLoginEnable = true' '#  AutomaticLogin = user1')"

manager gdm3
mkdir -p "$ROOT/etc/gdm3"
printf '# The settings go under [daemon]\n' > "$ROOT/etc/gdm3/custom.conf"
run_script "$SCRIPT" daniel
check "a comment that names [daemon] is not the section" test "$(cat "$ROOT/etc/gdm3/custom.conf")" = "$(printf '%s\n' '# The settings go under [daemon]' '[daemon]' 'AutomaticLoginEnable=true' 'AutomaticLogin=daniel')"

manager lightdm
printf 'noautologin:x:976:\n' > "$ROOT/etc/group"
run_script "$SCRIPT" daniel
status_is 0 "LightDM with a group whose name only ends in autologin"
not_called gpasswd

manager greetd
mkdir -p "$ROOT/etc/greetd" "$ROOT/etc/pam.d"
echo '[default_session]' > "$ROOT/etc/greetd/config.toml"
printf '%s\n' 'auth include system-login' 'session required pam_env.so' '#session optional pam_env.so user_readenv=1' 'session include system-login' > "$ROOT/etc/pam.d/greetd"
run_script "$SCRIPT" daniel
check "the line goes before the first session line, pam_env or not" test "$(cat "$ROOT/etc/pam.d/greetd")" = "$(printf '%s\n' 'auth include system-login' 'session optional pam_env.so readenv=0 conffile=/etc/security/virtual-monitor-session.conf' 'session required pam_env.so' '#session optional pam_env.so user_readenv=1' 'session include system-login')"

# Debian and Ubuntu's greetd 0.10.3: @include login, then optional -auth and -session lines
manager greetd
mkdir -p "$ROOT/etc/greetd" "$ROOT/etc/pam.d"
echo '[default_session]' > "$ROOT/etc/greetd/config.toml"
printf '%s\n' '#%PAM-1.0' '@include login' '-auth        optional        pam_gnome_keyring.so' '-auth        optional        pam_kwallet5.so' '-session     optional        pam_gnome_keyring.so auto_start' '-session     optional        pam_kwallet5.so auto_start' > "$ROOT/etc/pam.d/greetd"
run_script "$SCRIPT" daniel
status_is 0 "greetd with the PAM service of Debian"
check "on Debian, the line goes before @include login, which brings pam_systemd" test "$(cat "$ROOT/etc/pam.d/greetd")" = "$(printf '%s\n' '#%PAM-1.0' 'session optional pam_env.so readenv=0 conffile=/etc/security/virtual-monitor-session.conf' '@include login' '-auth        optional        pam_gnome_keyring.so' '-auth        optional        pam_kwallet5.so' '-session     optional        pam_gnome_keyring.so auto_start' '-session     optional        pam_kwallet5.so auto_start')"

manager greetd
mkdir -p "$ROOT/etc/greetd" "$ROOT/etc/pam.d"
echo '[default_session]' > "$ROOT/etc/greetd/config.toml"
printf '%s\n' 'auth include login' '-session optional pam_kwallet5.so auto_start' 'session required pam_env.so readenv=1' > "$ROOT/etc/pam.d/greetd"
run_script "$SCRIPT" daniel
check "a -session line counts, and a last pam_env line keeps the line in the file" test "$(cat "$ROOT/etc/pam.d/greetd")" = "$(printf '%s\n' 'auth include login' 'session optional pam_env.so readenv=0 conffile=/etc/security/virtual-monitor-session.conf' '-session optional pam_kwallet5.so auto_start' 'session required pam_env.so readenv=1')"

echo "# folders with the name of a file"
manager sddm
mkdir -p "$ROOT/usr/share/wayland-sessions/a-folder.desktop"
run_script "$SCRIPT" daniel
check "a folder is no desktop session" grep -qx "Session=plasma" "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf"

manager greetd
mkdir -p "$ROOT/etc/greetd" "$ROOT/etc/pam.d/greetd"
echo '[default_session]' > "$ROOT/etc/greetd/config.toml"
run_script "$SCRIPT" daniel
status_is 0 "greetd with a folder where its PAM service goes"
contains "$OUTPUT" "no $ROOT/etc/pam.d/greetd" "a folder is no PAM service"

manager cosmic-greeter
mkdir -p "$ROOT/etc/greetd/cosmic-greeter.toml"
echo '[default_session]' > "$ROOT/etc/greetd/config.toml"
run_script "$SCRIPT" daniel
status_is 1 "cosmic-greeter with a folder where its configuration goes"
contains "$ERRORS" "greetd has no configuration: no $ROOT/etc/greetd/cosmic-greeter.toml." "a folder is no cosmic-greeter.toml"
check "cosmic-greeter leaves config.toml alone" grep -qx '\[default_session\]' "$ROOT/etc/greetd/config.toml"

manager gdm3
mkdir -p "$ROOT/etc/gdm3/daemon.conf"
run_script "$SCRIPT" daniel
status_is 0 "GDM with a folder named daemon.conf"
check "a folder is no daemon.conf" grep -qx "AutomaticLogin=daniel" "$ROOT/etc/gdm3/custom.conf"

manager sddm
mkdir -p "$ROOT/etc/sddm.conf"
run_script "$SCRIPT" daniel
status_is 0 "SDDM with a folder named sddm.conf"
check "a folder is no sddm.conf" grep -qx "User=daniel" "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf"

echo "# user names with upper case"
# useradd takes them, and every display manager gets the name as it is
manager gdm
run_script "$SCRIPT" Daniel
status_is 0 "GDM takes a user name with upper case"
check "GDM logs in the user with upper case" test "$(cat "$ROOT/etc/gdm/custom.conf")" = "$(printf '[daemon]\nAutomaticLoginEnable=true\nAutomaticLogin=Daniel')"

manager sddm
run_script "$SCRIPT" Daniel
status_is 0 "SDDM takes a user name with upper case"
check "SDDM logs in the user with upper case" test "$(cat "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf")" = "$(printf '[Autologin]\nUser=Daniel\nSession=plasma')"

manager lightdm
run_script "$SCRIPT" Daniel
status_is 0 "LightDM takes a user name with upper case"
check "LightDM logs in the user with upper case" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf")" = "$(printf '[Seat:*]\nautologin-user=Daniel\nautologin-user-timeout=0\nautologin-session=plasma')"

manager greetd
mkdir -p "$ROOT/etc/greetd"
echo '[default_session]' > "$ROOT/etc/greetd/config.toml"
run_script "$SCRIPT" Daniel
status_is 0 "greetd takes a user name with upper case"
check "greetd logs in the user with upper case" test "$(sed -n '/^\[initial_session\]/,$p' "$ROOT/etc/greetd/config.toml")" = "$(printf '%s\n' '[initial_session]' 'command = "/usr/bin/startplasma-wayland"' 'user = "Daniel"')"

manager gdm
run_script "$SCRIPT" _Daniel.Neto-2
status_is 0 "takes a user name with _, ., - and digits after the first letter"
check "logs in the user with _, ., - and digits" grep -qx "AutomaticLogin=_Daniel.Neto-2" "$ROOT/etc/gdm/custom.conf"

echo "# fully qualified user names"
# SSSD, FreeIPA and Active Directory users log in as user@domain, the name the app passes; every
# display manager gets it as it is
QUALIFIED=jdoe@corp.example.com
manager gdm
run_script "$SCRIPT" "$QUALIFIED"
status_is 0 "GDM takes a user name with @"
check "GDM logs in the user with @" test "$(cat "$ROOT/etc/gdm/custom.conf")" = "$(printf '[daemon]\nAutomaticLoginEnable=true\nAutomaticLogin=jdoe@corp.example.com')"

manager sddm
run_script "$SCRIPT" "$QUALIFIED"
status_is 0 "SDDM takes a user name with @"
check "SDDM logs in the user with @" test "$(cat "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf")" = "$(printf '[Autologin]\nUser=jdoe@corp.example.com\nSession=plasma')"

manager lightdm
printf 'autologin:x:975:\n' > "$ROOT/etc/group"
run_script "$SCRIPT" "$QUALIFIED"
status_is 0 "LightDM takes a user name with @"
check "LightDM logs in the user with @" test "$(cat "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf")" = "$(printf '[Seat:*]\nautologin-user=jdoe@corp.example.com\nautologin-user-timeout=0\nautologin-session=plasma')"
called "gpasswd -a jdoe@corp.example.com autologin"

manager greetd
mkdir -p "$ROOT/etc/greetd"
echo '[default_session]' > "$ROOT/etc/greetd/config.toml"
run_script "$SCRIPT" "$QUALIFIED"
status_is 0 "greetd takes a user name with @"
check "greetd logs in the user with @" test "$(sed -n '/^\[initial_session\]/,$p' "$ROOT/etc/greetd/config.toml")" = "$(printf '%s\n' '[initial_session]' 'command = "/usr/bin/startplasma-wayland"' 'user = "jdoe@corp.example.com"')"

echo "# openSUSE"
# The automatic login part of openSUSE's /etc/sysconfig/displaymanager, as the package writes it,
# with the user $1 (empty: nobody)
sysconfig_with() {
    printf '%s\n' '## Type:    string' '## Default:' '#' '# Define the user whom should get logged in without request.' '#' "DISPLAYMANAGER_AUTOLOGIN=\"$1\"" '' '## Type:        yesno' 'DISPLAYMANAGER_PASSWORD_LESS_LOGIN="no"'
}

# An openSUSE system: display-manager.service points to display-manager-legacy.service, which
# starts the display manager update-alternatives chose ($1), and the sysconfig file has no user
opensuse() {
    manager display-manager-legacy
    mkdir -p "$ROOT/etc/alternatives" "$ROOT/etc/sysconfig"
    ln -s "/usr/lib/X11/displaymanagers/$1" "$ROOT/etc/alternatives/default-displaymanager"
    sysconfig_with "" > "$ROOT/etc/sysconfig/displaymanager"
}

SYSCONFIG_FILE="etc/sysconfig/displaymanager"

opensuse gdm
mkdir -p "$ROOT/etc/gdm"
printf '[daemon]\n' > "$ROOT/etc/gdm/custom.conf"
run_script "$SCRIPT" daniel
status_is 0 "turns auto-login on with openSUSE's GDM"
contains "$OUTPUT" "Automatic login of daniel: on (gdm)" "takes the display manager update-alternatives chose for display-manager-legacy.service"
check "openSUSE's GDM gets the user in custom.conf" test "$(cat "$ROOT/etc/gdm/custom.conf")" = "$(printf '[daemon]\nAutomaticLoginEnable=true\nAutomaticLogin=daniel')"
check "and in DISPLAYMANAGER_AUTOLOGIN, which it reads over custom.conf" test "$(cat "$ROOT/$SYSCONFIG_FILE")" = "$(sysconfig_with daniel)"
check "keeps a copy of the sysconfig file" test "$(cat "$ROOT/$SYSCONFIG_FILE.before-auto-login")" = "$(sysconfig_with "")"
contains "$OUTPUT" "    $ROOT/$SYSCONFIG_FILE" "lists the sysconfig file"

run_script "$SCRIPT" daniel off
status_is 0 "turns auto-login off with openSUSE's GDM"
check "off empties DISPLAYMANAGER_AUTOLOGIN, which would log the user in" test "$(cat "$ROOT/$SYSCONFIG_FILE")" = "$(sysconfig_with "")"
check "off keeps the first copy of the sysconfig file" test "$(cat "$ROOT/$SYSCONFIG_FILE.before-auto-login")" = "$(sysconfig_with "")"

opensuse sddm
run_script "$SCRIPT" daniel
status_is 0 "turns auto-login on with openSUSE's SDDM"
contains "$OUTPUT" "Automatic login of daniel: on (sddm)" "takes SDDM from update-alternatives"
check "openSUSE's SDDM gets the drop-in" test "$(cat "$ROOT/etc/sddm.conf.d/virtual-monitor-autologin.conf")" = "$(printf '[Autologin]\nUser=daniel\nSession=plasma')"
check "and DISPLAYMANAGER_AUTOLOGIN, which it takes for the user even when empty" test "$(cat "$ROOT/$SYSCONFIG_FILE")" = "$(sysconfig_with daniel)"

sysconfig_with alice > "$ROOT/$SYSCONFIG_FILE"
run_script "$SCRIPT" daniel off
status_is 0 "turns auto-login off with openSUSE's SDDM"
check "off empties the user YaST set in DISPLAYMANAGER_AUTOLOGIN" test "$(cat "$ROOT/$SYSCONFIG_FILE")" = "$(sysconfig_with "")"

opensuse lightdm
run_script "$SCRIPT" daniel
status_is 0 "turns auto-login on with openSUSE's LightDM"
contains "$OUTPUT" "Automatic login of daniel: on (lightdm)" "takes LightDM from update-alternatives"
check "openSUSE's LightDM gets the drop-in" grep -qx 'autologin-user=daniel' "$ROOT/etc/lightdm/lightdm.conf.d/60-virtual-monitor-autologin.conf"
check "and DISPLAYMANAGER_AUTOLOGIN, which it reads over its files when set" test "$(cat "$ROOT/$SYSCONFIG_FILE")" = "$(sysconfig_with daniel)"

run_script "$SCRIPT" daniel off
status_is 0 "turns auto-login off with openSUSE's LightDM"
check "off empties DISPLAYMANAGER_AUTOLOGIN for LightDM" test "$(cat "$ROOT/$SYSCONFIG_FILE")" = "$(sysconfig_with "")"

# The display managers read the first DISPLAYMANAGER_AUTOLOGIN line, the shell the last
opensuse gdm
printf '%s\n' 'DISPLAYMANAGER_REMOTE_ACCESS="no"' '#DISPLAYMANAGER_AUTOLOGIN="example"' ' DISPLAYMANAGER_AUTOLOGIN = "alice"' 'DISPLAYMANAGER_STARTS_XSERVER="yes"' 'DISPLAYMANAGER_AUTOLOGIN="bob"' > "$ROOT/$SYSCONFIG_FILE"
run_script "$SCRIPT" daniel
status_is 0 "turns auto-login on with two DISPLAYMANAGER_AUTOLOGIN lines"
check "the user goes in place of the first line, the second goes and the commented one stays" test "$(cat "$ROOT/$SYSCONFIG_FILE")" = "$(printf '%s\n' 'DISPLAYMANAGER_REMOTE_ACCESS="no"' '#DISPLAYMANAGER_AUTOLOGIN="example"' 'DISPLAYMANAGER_AUTOLOGIN="daniel"' 'DISPLAYMANAGER_STARTS_XSERVER="yes"')"

opensuse gdm
printf '%s\n' 'DISPLAYMANAGER_REMOTE_ACCESS="no"' > "$ROOT/$SYSCONFIG_FILE"
run_script "$SCRIPT" daniel
status_is 0 "turns auto-login on with no DISPLAYMANAGER_AUTOLOGIN line"
check "adds the line at the end, since GDM logs in nobody without it" test "$(cat "$ROOT/$SYSCONFIG_FILE")" = "$(printf '%s\n' 'DISPLAYMANAGER_REMOTE_ACCESS="no"' 'DISPLAYMANAGER_AUTOLOGIN="daniel"')"

opensuse gdm
rm "$ROOT/$SYSCONFIG_FILE"
mkdir "$ROOT/$SYSCONFIG_FILE"
run_script "$SCRIPT" daniel
status_is 0 "turns auto-login on with a folder for the sysconfig file"
check "leaves the folder alone" test -z "$(ls -A "$ROOT/$SYSCONFIG_FILE")"
check "keeps no copy of the folder" test ! -e "$ROOT/$SYSCONFIG_FILE.before-auto-login"

manager gdm
run_script "$SCRIPT" daniel
check "with no sysconfig file, writes none" test ! -e "$ROOT/etc/sysconfig"

manager greetd
mkdir -p "$ROOT/etc/greetd" "$ROOT/etc/sysconfig"
echo '[default_session]' > "$ROOT/etc/greetd/config.toml"
sysconfig_with "" > "$ROOT/$SYSCONFIG_FILE"
run_script "$SCRIPT" daniel
status_is 0 "turns greetd auto-login on with a sysconfig file"
check "greetd, which does not read it, leaves the sysconfig file alone" test ! -e "$ROOT/$SYSCONFIG_FILE.before-auto-login"

# Leap 15's xdm package ships display-manager.service itself, which no link in /etc points to
opensuse gdm
rm "$ROOT/etc/systemd/system/display-manager.service"
mkdir -p "$ROOT/usr/lib/systemd/system"
touch "$ROOT/usr/lib/systemd/system/display-manager.service"
run_script "$SCRIPT" daniel
status_is 0 "turns auto-login on with Leap 15's display-manager.service"
contains "$OUTPUT" "Automatic login of daniel: on (gdm)" "takes the display manager update-alternatives chose on Leap 15"
check "Leap 15's GDM gets DISPLAYMANAGER_AUTOLOGIN" test "$(cat "$ROOT/$SYSCONFIG_FILE")" = "$(sysconfig_with daniel)"

# systemctl enable --force sddm.service points display-manager.service to SDDM's own unit
ln -s /usr/lib/systemd/system/sddm.service "$ROOT/etc/systemd/system/display-manager.service"
run_script "$SCRIPT" daniel
status_is 0 "turns auto-login on with display-manager.service pointing to SDDM's unit on Leap 15"
contains "$OUTPUT" "Automatic login of daniel: on (sddm)" "the unit display-manager.service points to wins over Leap 15's own and the alternative"

opensuse console
run_script "$SCRIPT" daniel
status_is 1 "refuses openSUSE's console choice, which starts no display manager"
contains "$ERRORS" "Unknown display manager (console)" "names the choice of update-alternatives"
check "an unknown choice leaves the sysconfig file alone" test ! -e "$ROOT/$SYSCONFIG_FILE.before-auto-login"

opensuse xdm
run_script "$SCRIPT" daniel
status_is 1 "refuses XDM, which has no automatic login"
contains "$ERRORS" "Unknown display manager (xdm)" "names XDM"

opensuse gdm
rm "$ROOT/etc/alternatives/default-displaymanager"
run_script "$SCRIPT" daniel
status_is 1 "refuses display-manager-legacy.service with no choice of update-alternatives"
contains "$ERRORS" "Unknown display manager (display-manager-legacy)" "names the unit when nothing was chosen"

echo "# unknown display manager"
manager xdm
run_script "$SCRIPT" daniel
status_is 1 "unknown display manager fails"
contains "$ERRORS" "Unknown display manager (xdm)" "names it"

new_case
run_script "$SCRIPT" daniel
status_is 1 "no display manager fails"
contains "$ERRORS" "Unknown display manager (none)" "says there is none"

echo "# failures and the real machine"
manager lightdm
printf 'autologin:x:975:\n' > "$ROOT/etc/group"
stub gpasswd 'exit 1'
run_script "$SCRIPT" daniel
status_is 1 "stops when joining the autologin group fails"

manager gdm3
UNSET_ROOT=1 run_script "$SCRIPT" 'Bad User'
status_is 1 "without ROOT, runs up to the user check"
contains "$ERRORS" "Invalid user name: Bad User" "without ROOT, works on /"

summary
