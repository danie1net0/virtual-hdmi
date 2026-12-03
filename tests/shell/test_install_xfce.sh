#!/usr/bin/env bash
# Tests scripts/install-xfce.sh with apt, debconf and systemctl simulated.
source "$(dirname "$0")/lib.sh"

SCRIPT="$PROJECT/scripts/install-xfce.sh"
AUTOLOGIN="etc/lightdm/lightdm.conf.d/50-autologin-xfce.conf"

# System with apt; the argument lists the polkit agent packages that have a candidate. apt-cache
# speaks Portuguese, as on a pt_BR install where sudo loads /etc/default/locale, unless LC_ALL=C.
system() {
    new_case
    local available="$1"
    stub debconf-set-selections 'cat >> "$(dirname "$0")/../debconf"'
    stub apt-get
    stub apt-cache "installed=Installed candidate=Candidate; [[ \"\${LC_ALL:-}\" == C ]] || { installed=Instalado candidate=Candidato; }; echo \"  \$installed: (none)\"; [[ \" $available \" == *\" \$2 \"* ]] && { echo \"  \$candidate: 1.0-1\"; exit 0; }; echo \"  \$candidate: (none)\""
    stub systemctl
}

gdm_autologin() {
    mkdir -p "$ROOT/etc/gdm3"
    printf '[daemon]\nAutomaticLoginEnable = true\nAutomaticLogin = %s\n' "$1" > "$ROOT/etc/gdm3/custom.conf"
}

echo "# user"
system "polkit-gnome"
FAKE_UID=1000 run_script "$SCRIPT" daniel
status_is 1 "fails without root"
contains "$ERRORS" "Run with sudo." "asks for sudo"
not_called apt-get

system "polkit-gnome"
run_script "$SCRIPT"
status_is 1 "fails without a user and without GDM"
contains "$ERRORS" "Give the user" "asks for the user"

system "polkit-gnome"
mkdir -p "$ROOT/etc/gdm3"
printf '[daemon]\n' > "$ROOT/etc/gdm3/custom.conf"
run_script "$SCRIPT"
status_is 1 "GDM without auto-login fails"

system "polkit-gnome"
FAKE_USER_EXISTS=0 run_script "$SCRIPT" ghost
status_is 1 "nonexistent user fails"
contains "$ERRORS" "User ghost does not exist." "says which user is missing"
check "the missing user is the only error" test "$(cat "$ERRORS")" = "User ghost does not exist."
not_called apt-get

# The user names auto-login.sh takes: id would read -u as an option, and take 1000 for a user
# number, which LightDM would then log in as nobody; the others would change autologin-user=
for name in -u -daniel @corp.example.com 'Daniel; rm -rf /' 'bad user'; do
    system "polkit-gnome"
    run_script "$SCRIPT" "$name"
    status_is 1 "rejects the user name $name"
    contains "$ERRORS" "Invalid user name: $name (letters, digits, _, ., - and @, not starting with - or @)." "says the user name $name is invalid"
    check "does not look the user name $name up" test "$(grep -c '^id -- ' "$CALLS")" = 0
    not_called apt-get
done

for name in 1000 0 . ..; do
    system "polkit-gnome"
    run_script "$SCRIPT" "$name"
    status_is 1 "rejects the user name $name"
    contains "$ERRORS" "Invalid user name: $name (all digits, . and .. are no user names)." "says the user name $name is no user name"
    check "does not look the user name $name up" test "$(grep -c '^id -- ' "$CALLS")" = 0
    not_called apt-get
done

system "polkit-gnome"
gdm_autologin 1000
run_script "$SCRIPT"
status_is 1 "rejects a GDM auto-login user of digits alone"
contains "$ERRORS" "Invalid user name: 1000 (all digits, . and .. are no user names)." "says the GDM user 1000 is no user name"
check "writes no auto-login for the GDM user 1000" test ! -e "$ROOT/$AUTOLOGIN"

# useradd takes a name that starts with a digit or a dot but is not digits alone, and the names of
# SSSD, FreeIPA and Active Directory users
for name in 1daniel .backup2 jdoe@corp.example.com first.last_name-2; do
    system "polkit-gnome"
    run_script "$SCRIPT" "$name"
    status_is 0 "takes the user name $name"
    check "logs in the user $name" grep -qxF "autologin-user=$name" "$ROOT/$AUTOLOGIN"
    called "id -- $name"
done

system "polkit-gnome"
gdm_autologin daniel
run_script "$SCRIPT"
status_is 0 "uses the GDM auto-login user"
contains "$ROOT/$AUTOLOGIN" "autologin-user=daniel" "configures auto-login for the GDM user"
called "id -- daniel"

system "polkit-gnome"
gdm_autologin daniel
run_script "$SCRIPT" maria
contains "$ROOT/$AUTOLOGIN" "autologin-user=maria" "the argument beats GDM"

system "polkit-gnome"
mkdir -p "$ROOT/etc/gdm3"
printf '%s\n' '[daemon]' 'AutomaticLogin = old' 'AutomaticLogin = daniel' '#  AutomaticLogin = user1' > "$ROOT/etc/gdm3/custom.conf"
run_script "$SCRIPT"
status_is 1 "GDM with a user but no AutomaticLoginEnable fails"
contains "$ERRORS" "Give the user" "without AutomaticLoginEnable, asks for the user"

system "polkit-gnome"
mkdir -p "$ROOT/etc/gdm3"
printf '%s\n' '[daemon]' 'AutomaticLoginEnable=true' 'AutomaticLogin = old' 'AutomaticLogin = daniel' '#  AutomaticLogin = user1' 'AutomaticLoginUser = someone' > "$ROOT/etc/gdm3/custom.conf"
run_script "$SCRIPT"
check "uses the last AutomaticLogin line, not a commented one nor another key" grep -qx "autologin-user=daniel" "$ROOT/$AUTOLOGIN"

# GNOME Settings turns the automatic login off with AutomaticLoginEnable=False, keeping the user
for enable in 'AutomaticLoginEnable=False' 'AutomaticLoginEnable = false' 'AutomaticLoginEnable=0' 'AutomaticLoginEnable=' '# AutomaticLoginEnable=true' 'AutomaticLoginEnable=true\nAutomaticLoginEnable=False'; do
    system "polkit-gnome"
    mkdir -p "$ROOT/etc/gdm3"
    printf "[daemon]\n$enable\nAutomaticLogin=daniel\n" > "$ROOT/etc/gdm3/custom.conf"
    run_script "$SCRIPT"
    status_is 1 "with $enable, GDM has no auto-login user"
    contains "$ERRORS" "Give the user" "with $enable, asks for the user"
    not_called apt-get
done

# GDM takes true in any case, or 1; the last AutomaticLoginEnable counts
for enable in 'AutomaticLoginEnable=true' 'AutomaticLoginEnable = TRUE' 'AutomaticLoginEnable=1' 'AutomaticLoginEnable=false\nAutomaticLoginEnable=True'; do
    system "polkit-gnome"
    mkdir -p "$ROOT/etc/gdm3"
    printf "[daemon]\nAutomaticLogin=daniel\n$enable\n" > "$ROOT/etc/gdm3/custom.conf"
    run_script "$SCRIPT"
    status_is 0 "with $enable, uses the GDM auto-login user"
    check "with $enable, logs in the GDM user" grep -qx "autologin-user=daniel" "$ROOT/$AUTOLOGIN"
done

system "polkit-gnome"
gdm_autologin ubuntu
printf '[daemon]\nAutomaticLoginEnable=true\nAutomaticLogin=debian\n' > "$ROOT/etc/gdm3/daemon.conf"
run_script "$SCRIPT"
check "reads daemon.conf before custom.conf, as Debian's gdm3 and auto-login.sh do" grep -qx "autologin-user=debian" "$ROOT/$AUTOLOGIN"

system "polkit-gnome"
gdm_autologin ubuntu
mkdir -p "$ROOT/etc/gdm3/daemon.conf"
run_script "$SCRIPT"
status_is 0 "with a folder named daemon.conf, installs"
check "a folder named daemon.conf is not the configuration: reads custom.conf, as auto-login.sh" grep -qx "autologin-user=ubuntu" "$ROOT/$AUTOLOGIN"

echo "# installation"
system "lxpolkit mate-polkit"
run_script "$SCRIPT" daniel
status_is 0 "instala"
check "debconf picks LightDM" grep -qx "lightdm shared/default-x-display-manager select lightdm" "$CASE/debconf"
called "apt-get update"
called "apt-get install -y --no-install-recommends xfce4 xfce4-terminal xfce4-settings lightdm lightdm-gtk-greeter xserver-xorg xserver-xorg-core x11-xserver-utils dbus-x11"
called "apt-get install -y --no-install-recommends lxpolkit"
not_called "apt-get install -y --no-install-recommends mate-polkit"
contains "$OUTPUT" "polkit agent: lxpolkit" "says which polkit agent it installed"
called "apt-cache policy policykit-1-gnome"
check "stops at the first available agent" test "$(grep -c '^apt-cache' "$CALLS")" = 3
check "the auto-login is exactly the XFCE session of the user, with no wait" test "$(cat "$ROOT/$AUTOLOGIN")" = "$(printf '%s\n' '[Seat:*]' 'autologin-user=daniel' 'autologin-user-timeout=0' 'autologin-session=xfce' 'user-session=xfce')"
check "LightDM is the default manager" test "$(cat "$ROOT/etc/X11/default-display-manager")" = "/usr/sbin/lightdm"
called "systemctl enable --force lightdm.service"

system ""
run_script "$SCRIPT" daniel
status_is 0 "continues without a polkit agent"
contains "$ERRORS" "no polkit agent available" "warns that the polkit agent is missing"
check "tries the four agents" test "$(grep -c '^apt-cache' "$CALLS")" = 4
check "installs no agent" test "$(grep -c '^apt-get install' "$CALLS")" = 1

system "policykit-1-gnome"
stub apt-get 'exit 100'
run_script "$SCRIPT" daniel
status_is 100 "apt failure stops the install"
check "does not configure LightDM if apt failed" test ! -e "$ROOT/$AUTOLOGIN"
not_called systemctl

echo "# environment"
system "polkit-gnome"
stub apt-get "echo \"frontend \${DEBIAN_FRONTEND:-}\" >> \"$CALLS\""
run_script "$SCRIPT" daniel
called "frontend noninteractive"

system "polkit-gnome"
stub awk
UNSET_ROOT=1 run_script "$SCRIPT"
status_is 1 "without ROOT, reads the GDM user and stops without one"
contains "$ERRORS" "Give the user" "without ROOT, works on /"

summary
