/* SPDX-License-Identifier: GPL-3.0-only */
/* A private-bus daemon with controllable readiness; no seat/device access. */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <dbus/dbus.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static volatile sig_atomic_t stopping;

static void stop(int sig)
{
    (void)sig;
    stopping = 1;
}

static void event(const char *type, const char *name)
{
    FILE *f = fopen("/run/events", "a");
    assert(f);
    fprintf(f, "%s %s %ld\n", type, name, (long)getpid());
    assert(fclose(f) == 0);
}

int main(int argc, char **argv)
{
    const char *name = strrchr(argv[0], '/');
    name = name ? name + 1 : argv[0];
    const char *bus = NULL, *path = NULL;
    if (!strcmp(name, "greetd")) {
        assert(argc == 3 && !strcmp(argv[1], "--config"));
        if (!strcmp(argv[2], "/etc/greetd/seat0.toml"))
            name = "greetd-seat0";
        else {
            assert(!strcmp(argv[2], "/etc/greetd/seat1.toml"));
            name = "greetd-seat1";
        }
    } else if (!strcmp(name, "sessiond")) {
        bus = "org.SGLogin.Sessiond1";
        path = "/org/SGLogin/Sessiond1";
    } else if (!strcmp(name, "seat-contextd")) {
        assert(argc == 3 && !strcmp(argv[1], "--vts") && !strcmp(argv[2], "7,8,9,10,11"));
        bus = "org.SGLogin.SeatContextd";
        path = "/org/SGLogin/SeatContextd";
    } else if (!strcmp(name, "seat-powerd")) {
        bus = "org.SGLogin.SeatPowerd";
        path = "/org/SGLogin/SeatPowerd";
    } else if (!strcmp(name, "logind-compatd")) {
        name = "logind-compat";
        bus = "org.freedesktop.login1";
        path = "/org/freedesktop/login1";
    }

    struct sigaction action = {.sa_handler = stop};
    assert(sigaction(SIGTERM, &action, NULL) == 0);
    event("start", name);
    DBusConnection *conn = NULL;
    char hold[128];
    snprintf(hold, sizeof hold, "/run/hold-%s", name);
    if (bus) {
        DBusError err = DBUS_ERROR_INIT;
        conn = dbus_bus_get_private(DBUS_BUS_SYSTEM, &err);
        assert(conn && !dbus_error_is_set(&err));
        dbus_connection_set_exit_on_disconnect(conn, 0);
        int result = dbus_bus_request_name(conn, bus, DBUS_NAME_FLAG_DO_NOT_QUEUE, &err);
        assert(!dbus_error_is_set(&err));
        assert(result == DBUS_REQUEST_NAME_REPLY_PRIMARY_OWNER || result == DBUS_REQUEST_NAME_REPLY_EXISTS);
        if (result == DBUS_REQUEST_NAME_REPLY_PRIMARY_OWNER)
            event("owned", name);
    }

    int responded = 0;
    while (!stopping) {
        if (!conn) {
            nanosleep(&(struct timespec){.tv_nsec = 20000000}, NULL);
            continue;
        }
        if (!dbus_connection_read_write(conn, 40))
            break;
        DBusMessage *msg;
        while ((msg = dbus_connection_pop_message(conn))) {
            if (dbus_message_has_path(msg, path) && access(hold, F_OK) != 0 &&
                dbus_message_is_method_call(msg, DBUS_INTERFACE_INTROSPECTABLE, "Introspect")) {
                if (!responded++)
                    event("ready", name);
                DBusMessage *reply = dbus_message_new_method_return(msg);
                const char *xml = "<node/>";
                assert(reply && dbus_message_append_args(reply, DBUS_TYPE_STRING, &xml, DBUS_TYPE_INVALID));
                assert(dbus_connection_send(conn, reply, NULL));
                dbus_message_unref(reply);
            }
            dbus_message_unref(msg);
        }
    }
    if (conn) {
        dbus_connection_close(conn);
        dbus_connection_unref(conn);
    }
    event("stop", name);
    return 0;
}
