/* SPDX-License-Identifier: GPL-3.0-only */
/* Read-only dependency/conflict validation against this Artix target.
 * Accept only pre-verified archive paths. Never commit or lock the database. */
#include <alpm.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static void fail(alpm_handle_t *handle, const char *action) {
    fprintf(stderr, "%s: %s\n", action, alpm_strerror(alpm_errno(handle)));
    exit(1);
}

int main(int argc, char **argv) {
    if (geteuid() == 0 || argc < 2) {
        fprintf(stderr, "usage (unprivileged): %s [--remove NAME] /absolute/archive ...\n", argv[0]);
        return 2;
    }
    alpm_errno_t error;
    alpm_handle_t *handle = alpm_initialize("/", "/var/lib/pacman/", &error);
    if (!handle) {
        fprintf(stderr, "initialize libalpm: %s\n", alpm_strerror(error));
        return 1;
    }
    if (alpm_option_add_architecture(handle, "x86_64") ||
        alpm_trans_init(handle, ALPM_TRANS_FLAG_NOLOCK))
        fail(handle, "initialize read-only transaction");

    int added = 0;
    alpm_db_t *local = alpm_get_localdb(handle);
    for (int i = 1; i < argc; ++i) {
        if (strcmp(argv[i], "--remove") == 0) {
            if (++i == argc || strcmp(argv[i], "base") == 0) {
                fprintf(stderr, "missing or forbidden removal\n");
                return 2;
            }
            alpm_pkg_t *pkg = alpm_db_get_pkg(local, argv[i]);
            if (!pkg || alpm_remove_pkg(handle, pkg)) fail(handle, argv[i]);
        } else if (argv[i][0] == '/') {
            alpm_pkg_t *pkg;
            if (alpm_pkg_load(handle, argv[i], 1, 0, &pkg) || alpm_add_pkg(handle, pkg))
                fail(handle, argv[i]);
            ++added;
        } else {
            fprintf(stderr, "require absolute archive path: %s\n", argv[i]);
            return 2;
        }
    }
    if (!added || !alpm_db_get_pkg(local, "base")) {
        fprintf(stderr, "base or package archive list is missing\n");
        return 1;
    }
    alpm_list_t *details = NULL;
    if (alpm_trans_prepare(handle, &details)) {
        error = alpm_errno(handle);
        if (error == ALPM_ERR_UNSATISFIED_DEPS) {
            for (alpm_list_t *p = details; p; p = p->next) {
                alpm_depmissing_t *missing = p->data;
                char *dep = alpm_dep_compute_string(missing->depend);
                fprintf(stderr, "%s requires %s\n", missing->target, dep);
                free(dep);
            }
        } else if (error == ALPM_ERR_CONFLICTING_DEPS) {
            for (alpm_list_t *p = details; p; p = p->next) {
                alpm_conflict_t *conflict = p->data;
                char *reason = alpm_dep_compute_string(conflict->reason);
                fprintf(stderr, "%s conflicts with %s (%s)\n", alpm_pkg_get_name(conflict->package1),
                        alpm_pkg_get_name(conflict->package2), reason);
                free(reason);
            }
        }
        fprintf(stderr, "prepare transaction: %s\n", alpm_strerror(error));
        return 1;
    }
    for (alpm_list_t *p = alpm_trans_get_remove(handle); p; p = p->next) {
        const char *name = alpm_pkg_get_name(p->data);
        if (strcmp(name, "base") == 0) return 1;
        printf("remove %s\n", name);
    }
    for (alpm_list_t *p = alpm_trans_get_add(handle); p; p = p->next)
        printf("add %s %s\n", alpm_pkg_get_name(p->data), alpm_pkg_get_version(p->data));
    alpm_trans_release(handle);
    alpm_release(handle);
    puts("Prepared package dependencies and conflicts; no changes applied");
    return 0;
}
