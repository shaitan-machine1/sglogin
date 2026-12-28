# Artix Linux installation

There is SGLogin core and DESC desktops. Core can be used by power users, who know what they are doing.

DESC is primarily intended for developers who might want to use that in their DE, and want to try this out and see how it works. Not recommended for normal or even power users.

# 1. Install SGLogin core on Artix Linux

This guide configures a single seat on an existing Artix system running **s6** or **dinit**.

This is all **experimental** and may **break your system**. It is intended for people who are interested in the project, are curious to try out, or want to ship it in their distro. This guide assumes you **know what you are doing**. If you don't know what you are doing, then at least use a disposable VM.

## 1. Prepare and install the packages

Log out of your desktop and see your greeter.

Switch to VT 1-6, outside of 7-12. Let's say you pick VT2.

Disable services of `Turnstile`, `Userspawn`, `Seatd`, `Elogind`, and your greeter/display manager(like `SDDM`/`Greetd`). After that check if your greeter is indeed **not** running(usually on VT7).

Then install:
```sh
sudo pacman -S --needed base-devel git
```

## 2. Installation

**VERY IMPORTANT for s6**. If you have services that depend on Elogind(e.g. Network manager), your boot DB will break. It will be fixed after you enable services at step 3. **DON'T reboot until that**, because you will have something like a bootloop.

---

Go into your preferred directory, clone the repo, build and install the packages:
```sh
git clone https://github.com/shaitan-machine1/sglogin.git
cd sglogin
./artix-install/install.sh
```

This script detects if your PID1 is dinit or s6-svscan. It will ask you to confirm if it's correct, then build and install corresponding service packages.

As for user service manager, there is only `dinit --user`, the script will ask you to confirm that.

The script doesn't silently install the packages, it build them, and shows you the pacman transaction where you confirm it. It will ask you to uninstall these packages, because of these conflicts:
- `logind-compat` conflicts with `elogind`(same for `elogind-<init>`)
- `libseat` conflicts with `seatd`
- `greetd-multiseatd` conflicts with `greetd` (same for `greetd-<init>`).

These are ok, and you can agree to uninstall them.

After installation, script will create `sglogin-packages-list` that shows you what packages were installed. `uninstall` script accepts this file. `uninstall` doesn't yet work as expected, so you need to manually uninstall packages from that list.


## 2. Enable sessiond in PAM

```sh
./artix-install/pam.sh status       # should be disabled
sudo ./artix-install/pam.sh enable
./artix-install/pam.sh status       # should be enabled
```

This is needed because artix's PAM stack doesn't know about `sessiond`. If it'll ever get upstreamed into Artix, you won't have to manage it yourself.


## 3. Enable system services

You will have these system services:
- `greetd-seat0`
- `logind-compat` - `Logind` compatibility daemon
- `sessiond` - Session manager and user service manager spawner, like `Turnstile`
- `seat-contextd` - daemon that handles your access to seat services.
- `seat-deviced` - seat device manager, like `Seatd`
- `seat-powerd` - seat power manager, like `Logind`'s power management(not yet `Upower`).

To have a full experience, enable explicitly:
- `sessiond` - because you want user service manager
- `logind-compat` - because you want logind compatibility
- `greetd-seat0` - because you want a greeter.

For dinit:
```sh
sudo dinitctl enable sessiond
sudo dinitctl enable logind-compat
sudo dinitctl enable greetd-seat0
```

For s6, this should enable your services and **fix the DB**. If this didn't work, and you entered elogind startup bootloop, please open an issue.
```sh
sudo s6 set enable -p sessiond logind-compat greetd-seat0
sudo s6 set commit
sudo s6 set apply
```

Write these one by one to check if s6 DB is ok:
```sh
# Should print nothing
s6-rc-db -c /etc/s6/rc/compiled check

# Should print "logind-compat"
s6-rc-db -c /etc/s6/rc/compiled contents logind

# Should print error: "elogind is not a valid identifier"
s6-rc-db -c /etc/s6/rc/compiled contents elogind
```

Greeter should be visible at this point. Now return back to VT2 and reboot your PC. All your services need a newly installed Logind and libelogind, I have no idea what you are running, so it's easier to just reboot your PC to have all the services freshly started.

## 4. Enable user services

After rebooting, you should see the greeter again, log in and start your desktop.

With dinit, you have the same commands as if you have Turnstile or Userspawn. Here is example to enable pipewire:
```sh
dinitctl --user list
dinitctl --user status pipewire
dinitctl --user enable pipewire
```

You should have your audio working by now.

## 4. If something went wrong

If your system isn't working, use live artix from USB drive to fix it. I have previously encountered issues with s6, and had to delete its repo and compiled DB, restored it, and it was working after that.

## 5. If you want to uninstall everything

Disable services that you have enabled and uninstall the packages. Then run:
```sh
sudo ./artix-install/pam.sh disable
```

Then run `uninstall.sh` that accepts a file with packages. It should work, but if it doesn't, manually uninstall packages listed in `sglogin-packages-list`.


# 2. Install DESC on Artix Linux

I'll add it later
