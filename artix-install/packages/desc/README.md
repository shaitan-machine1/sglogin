# DESC Artix packages

This split recipe builds `desc`, `desc-dinit`, `niri-desc`, `plasma-desc`, `noctalia-desc-dinit`, and `pipewire-desc-dinit`. The implementation, contract and smoke tests live in the [DESC repository](https://github.com/shaitan-machine1/desc). The desktop packages do not pull in the optional services. To configure PipeWire, enable the individual services, such as `wireplumber` and `pipewire-pulse`.

`makepkg --cleanbuild` fetches and builds the pinned DESC revision.

`plasma-desc` requires the managed ICE replacement behavior in `plasma-workspace-sglogin` 6.8.3-4 or later. See the separate [Plasma Workspace recipe](../plasma-workspace/PKGBUILD).
