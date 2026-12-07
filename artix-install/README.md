# Install SGLogin on Artix Linux

This guide configures a single seat on an existing Artix system running **s6** or **dinit**.

This is all **experimental** and may **break your system**. It is intended for people who are interested in the project, are curious to try out, or want to ship it in their distro. This guide assumes you **know what you are doing**. If you don't know what you are doing, then at least use a disposable VM.

## 1. Prepare and install the packages

Log out of your desktop and see your greeter.

Switch to VT 1-6, outside of 7-12. Let's say you pick VT2.

If you use system services that depend on elogind, I recommend temporarily disabling them to avoid problems with your init system services.

You will need internet connection, so if you use network manager, I suggest to temporarily disable its service and use something that doesn't depend on Elogind, for example Connman. After installation, you can uninstall connman and bring back network manager:

```sh
sudo pacman -S connman connman-<your-init>
# then enable and start connman service
```

Disable services of `Turnstile`, `Userspawn`, `Seatd`, `Elogind`, and your greeter/display manager(like `SDDM`/`Greetd`). After that check if your greeter is indeed **not** running(usually on VT7).

Then install:
```sh
sudo pacman -S --needed base-devel git
```

# 2. Installation

Go into your preferred directory, clone the repo, build and install the packages:
```sh
git clone https://github.com/shaitan-machine1/sglogin.git
cd sglogin
./artix-install/install.sh
```

This script detects if your PID1 is dinit or s6-svscan, and will build and install corresponding service packages.

It will ask you to confirm if init system is correct,what service manager you want as your user service manager, and whether you want to also install pipewire into it.

Script builds everything, and only after that shows you pacman package transaction. It will have conflicts, pacman will ask you to uninstall it:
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

### s6-frontend

SGLogin ships s6-frontend patch and `--user` flag configuration, because:
- s6-frontend only supports XDG variables in its config, not $HOME path. A patch fixes that.
- Artix does not ship config for `--user` flag.

---

You now should have these system services:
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
Dinit will pull up everything else.

For s6, it probably is this:
```sh
sudo s6 -p set enable sessiond logind-compat greetd-seat0
sudo s6 set commit
sudo s6 set apply
```

I have no idea what to do with s6 if anything goes wrong. I hope you know what you're doing.

Greeter should be visible at this point. Now return back to VT2 and reboot your PC, because Elogind is already running, because of its D-Bus activation.

## 4. Enable user services

After rebooting, you should see the greeter again, log in and start your desktop.

With dinit, you have the same commands as if you have Turnstile or Userspawn. Here is example to enable pipewire:
```sh
dinitctl --user list
dinitctl --user status pipewire
dinitctl --user enable pipewire
```

For s6, use:
```sh
s6 --user live status
s6 --user set enable pipewire
s6 --user set commit
s6 --user set apply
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
