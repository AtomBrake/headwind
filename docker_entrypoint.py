"""The Docker image's entrypoint (Dockerfile: ENTRYPOINT ["python", "/app/docker_entrypoint.py"]): runs the command (Gunicorn, or whatever
`docker run` was given) as the unprivileged headwind user. Python, not a shell script, so the image needs no shell.

Older images ran as root, so an existing data folder belongs to root: while still root, hand over whatever isn't the user's yet (only
those, so a later start doesn't rewrite the whole folder), then drop root. Started with --user, it's already not root and changes nothing. If
something can't be handed over (a read-only data folder, NFS that maps root to nobody), it says so and stays root, as before, rather than start
an app that can't read its own files.

Before Gunicorn, the database is brought up to this version (python -m database migrate, database.STEPS), so a long change on a big database
isn't cut short by Gunicorn's worker timeout. It gets Gunicorn's address, for a page with the progress. If the database is from a newer Headwind, it stops there, saying so.

Only the standard library: this runs before anything else, and imports nothing of the app's."""
import ctypes
import os
import shutil
import stat
import subprocess
import sys

USER = 'headwind'
UID = GID = 1000            # the Dockerfile makes the user with these ids
HOME = '/home/headwind'
DATA = '/data'
TOKENS = '/app/.garmin_tokens'
OLD_TOKENS = '/data/garmin_tokens'     # where the old Windows app kept the Garmin sign-in, inside its data folder
AVATARS = '/data/avatars'              # the target of /app/static/avatars
MAPS = '/data/brouter/segments4'       # the route planner's map files, which the brouter container reads (docker-compose.yml)

PR_SET_NO_NEW_PRIVS = 38    # linux/prctl.h


def say(message):
    print(f'Headwind: {message}', file=sys.stderr, flush=True)


def _entries(path):
    """The names in a folder, or none if it's missing, not a folder or can't be read (as `ls -A` would print nothing)."""
    try:
        return os.listdir(path)
    except OSError:
        return []


def make_folders(paths):
    for path in paths:
        try:
            os.makedirs(path, exist_ok=True)
        except OSError:
            pass


def copy_old_garmin_tokens(old, new):
    """A data folder moved across from the old Windows app brings its Garmin sign-in along in garmin_tokens/: copy it to where the image looks,
    only while this container has no sign-in of its own. The old folder is left alone."""
    if not _entries(old) or _entries(new):
        return False
    try:
        shutil.copytree(old, new, symlinks=True, dirs_exist_ok=True)
    except OSError:     # shutil.Error too
        return False
    say(f'copied the Garmin sign-in from {old} (the Windows app\'s layout) to {new}.')
    return True


def hand_over(paths, uid, gid):
    """Give uid:gid every file and folder under `paths` (the folders themselves included) that isn't already theirs, without following symlinks
    (find -exec chown -h). Like find, it carries on past a failure, and says at the end whether everything went: True if it did."""
    ok = True
    todo = list(paths)
    while todo:
        path = todo.pop()
        try:
            st = os.lstat(path)
        except OSError:
            ok = False
            continue
        if st.st_uid != uid or st.st_gid != gid:
            try:
                os.chown(path, uid, gid, follow_symlinks=False)
            except OSError:
                ok = False
        if stat.S_ISDIR(st.st_mode):
            try:
                with os.scandir(path) as found:
                    todo.extend(entry.path for entry in found)
            except OSError:
                ok = False
    return ok


def no_new_privs():
    """prctl(PR_SET_NO_NEW_PRIVS): nothing this process or its children run can gain privileges (setpriv --no-new-privs)."""
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        err = ctypes.get_errno()
        raise OSError(err, f'prctl(PR_SET_NO_NEW_PRIVS): {os.strerror(err)}')


def drop_root(user, uid, gid, home):
    """As setpriv --reuid --regid --init-groups --no-new-privs, then HOME: the supplementary groups first, then the group, then the user."""
    os.initgroups(user, gid)
    os.setgid(gid)
    os.setuid(uid)
    no_new_privs()
    os.environ['HOME'] = home


def bind_address(argv):
    """[the address Gunicorn is told to listen on], or [] when the command has none: the page with the progress answers there while the
    database is updated (services/wait_page.py)."""
    for i, a in enumerate(argv):
        if a in ('--bind', '-b') and i + 1 < len(argv):
            return [argv[i + 1]]
        if a.startswith('--bind='):
            return [a[len('--bind='):]]
    return []


def main(argv):
    # MAPS too: if Docker made it for the brouter container after the handover, it would be root's, and Headwind couldn't write a map there.
    make_folders([AVATARS, TOKENS, MAPS])
    copy_old_garmin_tokens(OLD_TOKENS, TOKENS)

    if os.geteuid() == 0:
        if hand_over([DATA, TOKENS], UID, GID):
            drop_root(USER, UID, GID, HOME)
        else:
            say(f"couldn't give the {USER} user (uid {UID}) the files in {DATA} and {TOKENS}, so it runs as root.")
            say('make them writable, or run the container with --user, to stop running as root.')

    if not argv:
        return 0
    if 'gunicorn' in ' '.join(argv):
        status = subprocess.call([sys.executable, '-m', 'database', 'migrate', *bind_address(argv)])
        if status != 0:
            return status

    sys.stdout.flush()
    sys.stderr.flush()
    try:
        os.execvp(argv[0], argv)    # Gunicorn's master becomes PID 1, so it gets docker stop's signal
    except OSError as e:
        say(f"couldn't run {argv[0]}: {e.strerror}")
        return 127 if isinstance(e, FileNotFoundError) else 126


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
