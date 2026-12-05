#!/bin/sh
# Kept only for a demo started from an older copy of docker-compose.demo.yml, whose entrypoint names this file: the entrypoint is
# demo/docker_entrypoint.py now. Delete this before the image loses its shell (TODO.md, step 3), once no demo's compose file names it.
exec python /app/demo/docker_entrypoint.py
