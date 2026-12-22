# atlas_reviewer controller image. One-off Fly Machine, no public port.
# Base: python:3.12.16-slim-bookworm manifest list, registry-1.docker.io
# Docker-Content-Digest on 2026-12-14. The builder selects its own platform
# from this list (linux/amd64 inside it is
# sha256:1475c4f5b6bcb7d35e57661d6f5d7429ec4041275633c15f2b49350ac898276d).
FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/opt/atlas \
    HOME=/home/atlas \
    ATLAS_REVIEWER_STATE_DIR=/home/atlas/.atlas-reviewer-state

RUN useradd --create-home --uid 10001 --shell /bin/false atlas

# git: the history acquisition (history_source.py) runs `git init`, `fetch`
# and `bundle`. The slim base image ships none, so every service review
# staged no history and lost git_log, git_show and git_blame, which marked
# the lenses that asked for them partial and the review incomplete.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

# requirements.txt is the repo's hashed pip-compile lock, dev tools included.
# There is no separate runtime lock. --require-hashes matches CI.
COPY requirements.txt /tmp/requirements.txt
RUN pip install --require-hashes --only-binary=:all: -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

COPY atlas_reviewer/*.py /opt/atlas/atlas_reviewer/
COPY atlas_reviewer/fixtures/eval-references /opt/atlas/atlas_reviewer/fixtures/eval-references
# The whole collapsed/skills tree: the controller reads the change
# bundle's synthesis.md at review time and falls back to the other
# entrypoints' lens bodies, so per-file copies here drift out of sync
# with those reads.
COPY collapsed/skills /opt/atlas/collapsed/skills
COPY skills/choosing-review-lenses/SKILL.md /opt/atlas/skills/choosing-review-lenses/SKILL.md
COPY atlas_reviewer/docker-entrypoint.sh /usr/local/bin/atlas-reviewer
RUN chmod 755 /usr/local/bin/atlas-reviewer

# Root only long enough for the entrypoint to chown the state volume.
# The entrypoint then continues as uid 10001.
WORKDIR /home/atlas

ENTRYPOINT ["/usr/local/bin/atlas-reviewer"]
CMD ["--help"]
