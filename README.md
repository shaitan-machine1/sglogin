# SGLogin

SGLogin is a login suite - a collection of mostly independent programs that manage seats, sessions, power. This is a very different way to organize the desktop. It is an alternative to [Systemd-logind][logind], [Elogind], [Seatd], [Turnstile].

There currently are no community chats. If you want to discuss anything related to the project, use [Github Discussions](https://github.com/shaitan-machine1/sglogin/discussions).

## Installation

See the [Artix Linux installation guide](artix-install/README.md) for a single-seat setup. You can choose s6 or dinit as your user service manager, it doesn't have to match with your init system. It is **mostly** a drop-in replacement for Elogind, see [Logind compatibility](#logind-compatibility)

## Repo list

**SGLogin core**: works with any desktop that supports Libseat. Core is independent from DESC.
| Repository | Description |
| --- | --- |
| [SGLogin][sglogin] | This overview and [Artix Linux packages](artix-packages/README.md). |
| [Multiseatd] | Seat manager - [Seat-contextd], [Seat-deviced], [Seat-powerd] |
| [Sessiond] | Session manager |
| [Libseat fork][libseat-fork] | C libseat with Multiseatd backend |
| [Greetd fork][greetd-fork] | Display manager / Greeter with [Seat-contextd] integration |
| [Logind-compat] | [Elogind]-based compatibility layer |

---

**DESC**: an experiment/attempt to standartize desktop session managers.
| Repository | Description |
| --- | --- |
| [DESC] | A specification/convention made to standartize desktop services, uses Dinit backend. Reasons for forking other projects are stated here. |
| [Dinit fork](https://github.com/shaitan-machine1/dinit) | added `--session` scope |
| [Niri fork](https://github.com/shaitan-machine1/niri) | added preset Wayland and X11 display |
| [Noctalia fork](https://github.com/shaitan-machine1/noctalia) | added support for absolute path `WAYLAND_DISPLAY`
| [KWin fork](https://github.com/shaitan-machine1/kwin) | added Libseat support |
| [Plasma Workspace fork](https://github.com/shaitan-machine1/plasma-workspace) | added preset KSMServer socket


# Why does this project exist?

1. Combine the best traits of [Elogind], [Seatd], [Turnstile],
2. Make a better desktop than all of them,
3. Make software that depends on systemd work on non-systemd distros.

## 1. Combine the best traits of [Elogind], [Seatd], [Turnstile]

### Best traits of [Logind]/[Elogind]

Like Elogind, the suite does not depend on systemd. And like both of them, SGLogin's components provide these features:

[Sessiond]:
- tracks sessions
- scopes its processes into cgroups
- reliably ends sessions.

[Seat-deviced]:
- supports multiseat setup
- knows about udev rules
- handles ACL for direct-access devices.

[Seat-powerd] handles power cycles and inhibitors

### Best traits of Seatd / Libseat

Like [Seatd], [Seat-deviced] brokers devices, and talks to clients over seatd-compatible connection.

Clients talk to [Seat-deviced] over libseat, so any compositor that supports libseat will work. All you need is to use SGLogin's [Libseat fork][libseat-fork].

### Best traits of Turnstile

[Sessiond] can spawn any user service manager(`s6`, `dinit --user`, etc.), similar to [Turnstile]'s service manager backend.

### Best traits of Seatd+Turnstile

Like [Seatd]/[Turnstile], [Seat-contextd]/[Seat-deviced]/[Sessiond] don't overlap in their functionalities.

It is tempting to conflate **login session** and **seat session** like Logind does [here](https://www.freedesktop.org/software/systemd/man/250/sd-login.html). Both [Turnstile] and [Seatd] do handle sessions, but those are different ones:

- A **login session** associates a user login with the processes started from it. You log in, every process you start from there belongs to your login session. [Turnstile] (partially) and [Sessiond] handle that.
- A **seat session** associates a client with a seat. After you start your login session, you start a compositor that connects to a device broker - this is where a **seat session** between compositor and device broker starts. [Seatd] and [Seat-deviced] provide that.

To avoid confusion, SGLogin calls seat session **seat context**(maybe I'll change this name).

---

Why is it bad to conflate seat context and login session?

[Logind] conflates them, and that's why if a login session is started on a seat, it gives **ALL** processes inside that session an implicit access to certain features:
- First process that calls `TakeControl` becomes session leader, and is able to access device broker with `TakeDevice`.
- Every process can access power management - e.g. `Suspend`, `Shutdown`, `Reboot`.

This is not a fine-grained access where only expected processes get access to device/power management.

## 2. Make a better desktop than all of them

I will use the terms:

**Desktop session**, aka **graphical session** - not a login session or a seat context. A desktop session is a running instance of a desktop environment or standalone compositor, spanning its lifetime from startup to termination.

**Desktop launcher** - the program invoked by the `Exec` field of a desktop entry to launch a desktop session. Desktop entries are stored in `/usr/share/wayland-sessions/`. For KDE, desktop launcher is `/usr/bin/startplasma-wayland`.

**Display manager**, aka **greeter** - a privileged program that shows login prompt on a seat's display, authenticates user, chooses desktop entry and launches desktop session.

### Explicit seat access for desktop session

- Logind gives seat access based on login session, meaning "All processes in a login session that was started on a seat can access seat".
- Seatd gives access based on UID, meaning "All processes with UID who can open seatd socket, can access seat".

I don't like either of these approaches. I think that if display manager is the one that launches desktop, it should also provide seat access, and provide it to **that desktop's services** only, not to all processes of that user or all processes of that login session.

Display manager should be in control of desktops that it launched. At any moment it should be able to pause desktop, show login prompt, log another user in, return back to original desktop. Display manager should decide which desktop gets seat access.

[Seat-contextd] is built specifically for that. It expects privileged display manager to open seat context, receive context authority FD, and pass it to an unprivileged desktop. [Seat-contextd] manages seat contexts and seat services, it does not provide any seat services by itself, like device management. (todo: refer to multiseatd/docs/)

Actual service providers are:
- [Seat-deviced] - seatd-like device broker
- [Seat-powerd] - power cycles/inhibitors manager.

After desktop launcher receives `authority FD`, we expect desktop to use this authority to open actual connections with service providers.

### Downside and upside of explicitness

Downside of this approach is, as explained above, that it needs a significant display manager integration, and optional desktop integration.

**Is desktop integration mandatory?** No, if your desktop's compositor already supports libseat, it will just work, all you need is SGLogin's [Libseat fork][libseat-fork].

**How will power management work without desktop integration?** Using [Logind compatibility layer](#logind-compatibility).

**Why do we need desktop integration at all?** Because [Seat-contextd] provides an authority to open connections, not already open connections to device or power manager. Your desktop launcher opens connections that it needs.

**Why not just provide 1 connection?** Because some of your desktop services may need device access(typically compositor), some may need power access(typically shell).

---

**[Seat-contextd] does NOT require DE integration.** This might sound contradictory, but we only need integration with desktop launcher, not DE itself. Desktop launcher doesn't have to part of DE. It would be wrong to put that complexity on a shell or a compositor or DE itself. I think desktop launcher is the right place to do it.

Desktop environments usually have their own service manager, but we can get rid of them. DE devs don't like it anyway. Gnome already ditched it and now [runs its DE services inside `systemd --user`](https://blogs.gnome.org/adrianvovk/2025/06/10/gnome-systemd-dependencies/).

Instead we want to move them back into session where they belong,  and use an actual service manager(aka init system, like `s6` or `dinit`) as a desktop launcher. This is **desktop session service manager**, as opposed to **user service manager**.

A service manager makes it easy to setup desktop services that will/won't receive authority to open seat connections. Suppose you use dinit, your service's `Exec=` line can call wrappers to drop authority or keep it.

```text
User
└── greetd
    │   Receives authority from seat-contextd
    │   Passes that authority down
    ▼
    Selected desktop entry
    └── Session service manager (e.g. dinit --session)
        │
        ├─ with-device ─ new connection ───► Compositor
        ├── with-power ─ new connection  ──► Desktop shell
        │
        └── without-seat ── no authority  ───► Settings services

        with-device: creates a seat-deviced connection, starts a service, service inherits the connection
        with-power : creates a seat-powerd  connection, starts a service, service inherits the connection
        
        without-seat: drops authority, starts service without a connection
```

Compositor receives an already open [seat-deviced] connection, and talks over [libseat][libseat-fork], as if it talks to normal [seatd]. Desktop shell receives a [seat-powerd] connection, and uses seat-powerd's library to talk to it.

## 3. Make software that depends on systemd work on non-systemd distros

Previously I mentioned that DEs are moving their services into `systemd --user`. I agree that service management shouldn't be a DE's job, but desktop **SESSION** services definitely shouldn't run in **USER** service manager.

I think they should stay in the session, but DEs should rely on normal service managers, not their own ones. Moving desktop session services into user service manager is bad for users and DE developers, because:
1. User service manager is one for all same-user sessions. You cannot log in to your account on 2 seats and launch the same desktop at the same time.
2. DE devs have to maintain code that asks systemd to start/stop services, do some weird schlongabonga with env(because it doesn't inherit session env), clearing past fails, etc. [KDE example](https://invent.kde.org/plasma/plasma-workspace/-/blob/master/startkde/startplasma.cpp)
3. DE has to depend on systemd, e.g. [Gnome systemd dependency](https://blogs.gnome.org/adrianvovk/2025/06/10/gnome-systemd-dependencies)

[DESC]'s dinit backend is made to solve that problem. It helps to run session service manager, and keeps the reusable logic in its helpers. KDE, Niri, Noctalia are supported. Gnome is next.

[DESC]'s README somewhat repeats the point of this README, I'll change it later to make it more consistent.

# Logind compatibility

SGLogin provides [Logind-compat] - a compatibility layer based on [Elogind], it provides systemd libraries and partial Login1 D-Bus compatibility. Software that is proven to work:
- Polkit
- Network Manager
- Upower
- Niri
- Noctalia

# OS portability

Every SGLogin component is Linux-specific:
- [Seat-contextd] uses VT and assumes Linux
- [Seat-deviced] resolves seat-device mappings in udev, assumes Linux-specific device FD revoking
- [Seat-powerd] knows about Linux-specific screen brightness controls
- [Sessiond] uses cgroups for scoping sessions.

There probably are even more linux-dependencies.

However, I designed the interfaces of SGLogin components to not be Linux-specific. Changing each component to support any Unix-like OS should be possible. I want to support other Unix-like OSes, but not yet ready to actually do it.

# Future plans

- Run KDE in a session service manager
- Make Gnome work on non-systemd distros
- Make [seat-powerd] a full replacement to [Upower]
- Maybe support Runit and Openrc as user service managers
- Maybe support other Unix-like OSes.

# Thanks to

[Elogind] devs for separating Logind from Systemd. SGLogin's Logind compatibility wouldn't be possible without you.

[Seatd] devs for seatd/libseat interfaces.

[Turnstile] devs for showing that user service manager and its spawner doesn't have to be tightly integrated.

Lennart Poettering(Systemd creator) for being the dictator. We're like the useless democratic politicians that can't agree what to do, and Lennart is the absolute evil dictator that will take over if we don't come to a concensus.

[sglogin]: https://github.com/shaitan-machine1/sglogin
[desc]: https://github.com/shaitan-machine1/desc
[logind-compat]: https://github.com/shaitan-machine1/logind-compat
[sessiond]: https://github.com/shaitan-machine1/sessiond

[multiseatd]: https://github.com/shaitan-machine1/multiseatd
[seat-contextd]: https://github.com/shaitan-machine1/multiseatd/tree/master/seat-contextd
[seat-deviced]: https://github.com/shaitan-machine1/multiseatd/tree/master/seat-deviced
[seat-powerd]: https://github.com/shaitan-machine1/multiseatd/tree/master/seat-powerd

[libseat-fork]: https://github.com/shaitan-machine1/seatd
[greetd-fork]: https://github.com/shaitan-machine1/greetd

[logind]: https://www.freedesktop.org/software/systemd/man/latest/systemd-logind.service.html
[elogind]: https://github.com/elogind/elogind
[turnstile]: https://github.com/chimera-linux/turnstile
[seatd]: https://github.com/kennylevinsen/seatd
