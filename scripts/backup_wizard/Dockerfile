# Short-lived container for Bede's backup setup (backup-setup.sh starts it).
# Built on the same Postgres major version as Bede's database so pg_dump
# matches the server, and so the restore check can run a separate temporary
# Postgres inside this container. Python and PyCryptodome come from Debian,
# the same library scripts/campus_backup.py and the API use.
#
# Build context is the repository root.
FROM postgres:16-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-pycryptodome \
 && rm -rf /var/lib/apt/lists/*

# The restore check's temporary database lives here. backup-setup.sh mounts
# a fresh anonymous volume on it, which Docker creates with this directory's
# permissions, so the person's own user id can write to it; the volume goes
# with the container.
RUN mkdir -m 1777 /work

WORKDIR /app
COPY scripts/campus_backup.py /app/scripts/campus_backup.py
COPY scripts/backup_wizard/recovery_key.py scripts/backup_wizard/backup_core.py scripts/backup_wizard/recovery_core.py scripts/backup_wizard/wizard.py /app/scripts/backup_wizard/
COPY scripts/backup_wizard/entrypoint.sh /app/entrypoint.sh
COPY site/assets/bede-portrait.png /app/BedeIcon.png
# The setup guide each step links to ("Help with this page"), served at /guide.
COPY scripts/user_guide/guide_help.py /app/scripts/user_guide/guide_help.py
COPY docs/user-guide/bede-setup-guide.html docs/user-guide/Bede-Setup-Guide.pdf /app/guide/

ENV BEDE_DIR=/bede BEDE_PG_BIN=/usr/lib/postgresql/16/bin BEDE_CHECK_TMP=/work \
    PYTHONDONTWRITEBYTECODE=1
EXPOSE 8766
ENTRYPOINT ["/bin/sh", "/app/entrypoint.sh"]
CMD []
