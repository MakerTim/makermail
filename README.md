# makermail

Mailserver op basis van [docker-mailserver](https://docker-mailserver.github.io/docker-mailserver/latest/).

Maak eerst je lokale config aan (`.env` staat niet in git):

```sh
cp .env.example .env
```

Zet daarna in `.env` de hostname (`MAIL_HOSTNAME=mail.makertim.nl`) en het postmaster-adres (`POSTMASTER_ADDRESS=postmaster@makertim.nl`).
`docker-compose.yml` haalt die waarden uit `.env`.

## Domeinen

Eén server (`mail.makertim.nl`) bedient meerdere maildomeinen:

- makertim.nl (hoofddomein)
- amstelscouting.nl
- h5n.nl
- paroba.nl
- scoutinghedera.nl
- scoutnl.nl
- scouttewater.nl

Een nieuw domein toevoegen = DNS-records hieronder voor dat domein + DKIM opnieuw genereren (stap 5) + accounts aanmaken.

## 1. DNS

Eenmalig, voor de server zelf:

| Type | Naam | Waarde |
|---|---|---|
| A | `mail.makertim.nl` | `<server-IP>` |
| PTR | `<server-IP>` | `mail.makertim.nl` |

Per maildomein (`<domein>` = elk domein uit de lijst hierboven):

| Type | Naam | Waarde |
|---|---|---|
| MX | `<domein>` | `10 mail.makertim.nl.` |
| TXT | `<domein>` | `v=spf1 mx -all` |
| TXT | `_dmarc.<domein>` | `v=DMARC1; p=quarantine; rua=mailto:postmaster@<domein>` |
| TXT | `mail._domainkey.<domein>` | *(volgt uit stap 5, per domein een eigen sleutel)* |

`v=spf1 mx -all` werkt voor elk domein, omdat `mx` verwijst naar de MX van dát domein, en die wijst naar deze server.

## 2. Certificaat (DNS-challenge via TransIP)

Let's Encrypt controleert via een TXT-record dat `mail.makertim.nl` van ons is; er zijn geen poorten voor nodig.
`certbot/transip-hook.py` zet en verwijdert dat record automatisch via de TransIP API.

### Eenmalig: API-toegang

1. TransIP-controlepaneel → Account → API: zet de API **aan**, zet het publieke IPv4-adres van deze server
   (`curl -4 ifconfig.me`) op de **whitelist** en maak een **key pair** aan met "alleen whitelist-IP's" aangevinkt.
   Zo is een uitgelekte key buiten deze server waardeloos (`TRANSIP_GLOBAL_KEY=false`, de standaard).
   Verandert het IP van de server, werk dan de whitelist bij, anders mislukt het verlengen.
2. Zet in `.env` je gebruikersnaam en de private key (TransIP toont die maar één keer):
   ```sh
   TRANSIP_LOGIN=<je TransIP-gebruikersnaam>
   TRANSIP_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----
   ...
   -----END PRIVATE KEY-----"
   ```
   Let op: `.env` gaat via `env_file` óók naar de mailserver-container, dus de key staat daar in de omgeving.
   Houd `.env` op `chmod 600`.

Test de hook los (zet en verwijdert een test-record):

```sh
docker compose run --rm -e CERTBOT_DOMAIN=mail.makertim.nl -e CERTBOT_VALIDATION=test \
  -e TRANSIP_PROPAGATION_SECONDS=0 --entrypoint python3 certbot /hooks/transip-hook.py auth
docker compose run --rm -e CERTBOT_DOMAIN=mail.makertim.nl -e CERTBOT_VALIDATION=test \
  --entrypoint python3 certbot /hooks/transip-hook.py cleanup
```

### Aanvragen en vernieuwen (automatisch)

De `certbot`-service draait permanent (`restart: unless-stopped`). Bij het starten vraagt hij het certificaat aan,
daarna kijkt hij elke 12 uur of het verlengd moet worden (90 dagen geldig, verlengen bij < 30 dagen over).
Mislukt een poging, dan probeert hij het na een uur opnieuw. docker-mailserver ziet een nieuw certificaat zelf
en herlaadt Postfix en Dovecot; herstarten is niet nodig.

Start certbot de eerste keer los, zodat het certificaat er is voordat de mailserver opstart:

```sh
docker compose up -d certbot
docker compose logs -f certbot     # wacht op "Successfully received certificate"
```

Certbot wacht na het zetten van het record `TRANSIP_PROPAGATION_SECONDS` (standaard 120 s) en ruimt het daarna op.
Faalt de validatie omdat het record nog niet zichtbaar was, verhoog die waarde dan.

Handig om te controleren:

```sh
docker compose run --rm certbot certificates          # vervaldatum
docker compose run --rm certbot renew --dry-run       # hele verlengketen testen tegen de staging-omgeving
```

Verloopt het certificaat, dan weigeren mailclients (IMAP/SMTP) de verbinding.

## 3. Starten

```sh
docker compose up -d
docker compose logs -f mailserver
```

Dit start ook `certbot` (als die nog niet draait).

## 4. Eerste account (binnen 2 minuten na de eerste start aanmaken)

```sh
docker exec -it mailserver setup email add tim@makertim.nl
docker exec -it mailserver setup email list

# postmaster@ is verplicht (RFC) voor elk domein; stuur ze door naar een echte mailbox
for d in makertim.nl amstelscouting.nl h5n.nl paroba.nl scoutinghedera.nl scoutnl.nl scouttewater.nl; do
  docker exec mailserver setup alias add "postmaster@$d" tim@makertim.nl
done
```

## 5. DKIM (per domein)

Geef álle domeinen expliciet op, anders tekent Rspamd alleen voor het domein van de hostname:

```sh
docker exec -it mailserver setup config dkim domain 'makertim.nl,amstelscouting.nl,h5n.nl,paroba.nl,scoutinghedera.nl,scoutnl.nl,scouttewater.nl'
ls docker-data/dms/config/rspamd/dkim/                     # één *.public.dns.txt per domein
docker compose restart mailserver
```

Zet de inhoud van elk `*.public.dns.txt`-bestand als TXT-record op `mail._domainkey.<domein>`.
Bij een nieuw domein: commando opnieuw draaien met de volledige lijst.

## 6. Mailclient

- IMAP: `mail.makertim.nl`, poort 993, SSL/TLS
- SMTP: `mail.makertim.nl`, poort 465 (SSL/TLS) of 587 (STARTTLS)
- Gebruikersnaam: volledig e-mailadres

## 7. Testen

- Stuur een mail naar het adres dat https://www.mail-tester.com geeft (doel: 10/10).
- Stuur een mail naar een Gmail-adres en bekijk "Origineel weergeven": SPF, DKIM en DMARC moeten op PASS staan.

## Backup

Alles wat ertoe doet staat in `docker-data/`. Back-up die map (bij voorkeur met de container gestopt, of met `rsync` + periodieke snapshot).
