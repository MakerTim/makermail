#!/bin/sh
# Entrypoint van de certbot-service (docker-compose.yml).
#
# Zonder argumenten: vraagt het certificaat aan of verlengt het als dat nodig is (< 30 dagen geldig),
# en kijkt daarna elke 12 uur opnieuw. Draait als gewone service met een restart-policy.
# docker-mailserver ziet zelf dat de certificaatbestanden veranderen en herlaadt Postfix/Dovecot.
#
# Met argumenten: gewoon certbot, bv. `docker compose run --rm certbot certificates`.
set -u

if [ $# -gt 0 ]; then
  exec certbot "$@"
fi

: "${MAIL_HOSTNAME:?MAIL_HOSTNAME ontbreekt}" "${POSTMASTER_ADDRESS:?POSTMASTER_ADDRESS ontbreekt}"

CHECK_INTERVAL=43200  # 12 uur
RETRY_INTERVAL=3600   # na een mislukte poging: 1 uur (ruim binnen de rate limits van Let's Encrypt)

# sh als PID 1 negeert SIGTERM standaard; zo stopt de container direct.
trap 'exit 0' TERM INT

while :; do
  if certbot certonly --non-interactive --manual --preferred-challenges=dns \
       --manual-auth-hook='python3 /hooks/transip-hook.py auth' \
       --manual-cleanup-hook='python3 /hooks/transip-hook.py cleanup' \
       --agree-tos --keep-until-expiring \
       -m "${POSTMASTER_ADDRESS}" -d "${MAIL_HOSTNAME}"; then
    wait_for=${CHECK_INTERVAL}
  else
    echo "certbot mislukt; nieuwe poging over ${RETRY_INTERVAL}s" >&2
    wait_for=${RETRY_INTERVAL}
  fi
  sleep "${wait_for}" &
  wait $!
done
