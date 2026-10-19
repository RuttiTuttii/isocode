# minimal sandbox for worker verification commands: busybox userland + python + pytest + git (~100 MB on disk, ~26 MB to download)
# build: scripts/build-sandbox-image.sh   (the harness mounts the task worktree at /workspace)
FROM alpine:3.20

RUN apk add --no-cache python3 py3-pytest git make \
    && ln -sf python3 /usr/bin/python

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /workspace
CMD ["sleep", "infinity"]
