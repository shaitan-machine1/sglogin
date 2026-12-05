# pipewire-s6-user

This package installs the optional `pipewire`, `pipewire-pulse`, and
`wireplumber` longruns and the `pipewire-user` bundle under `/etc/s6/user/sv`.
The services need a running per-user s6-rc setup that loads that directory,
not a specific launcher. PipeWire waits for the packaged user D-Bus.
Installation does not add the audio services or D-Bus to the user's `default`
bundle. Explicitly enabling PipeWire with dependency pulling also enables D-Bus.

With the SGLogin user manager, start the complete graph for the current login
with:

```sh
s6-rc -l "$XDG_RUNTIME_DIR/s6/live" -u change pipewire-user
```

`pipewire-pulse` and `wireplumber` depend on `pipewire`. PipeWire readiness is
checked with `pw-cli`, and PulseAudio compatibility readiness with `pactl`.
WirePlumber has no stable native readiness channel in this package and is
therefore considered up when supervision successfully starts its process.

Run `s6 --user set enable -p pipewire-user` and `s6 --user apply` to select
the bundle on future logins.
