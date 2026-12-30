# Bede's own engine on Windows: Docker Engine in a small Linux environment
# that belongs to Bede alone, run by Windows' own WSL 2. Built into the
# installer by build.sh; Docker Desktop is not used, opened or needed.
FROM docker:29.10.1-dind@sha256:637dfe00c0d4978768f4037864ecf8cb35f7a7ca6125f588fda21846f324141f
# sshd serves one local pipe (sshd_config), never a network port.
RUN apk add --no-cache openssh-server-pam openssh-sftp-server && ln -sf sshd.pam /usr/sbin/sshd
COPY wsl.conf /etc/wsl.conf
COPY sshd_config /etc/bede-sshd_config
COPY daemon.json /etc/docker/daemon.json
COPY --chmod=755 bede-engine /usr/local/sbin/bede-engine
