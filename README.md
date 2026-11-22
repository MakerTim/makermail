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

## 2. Certificaat (DNS-challenge, handmatig)

Let's Encrypt controleert via een TXT-record dat `mail.makertim.nl` van ons is; er zijn geen poorten voor nodig.

```sh
docker compose run --rm certbot
```

Certbot toont een waarde en wacht. Zet die als TXT-record:

| Type | Naam | Waarde |
|---|---|---|
| TXT | `_acme-challenge.mail.makertim.nl` | *(de waarde die certbot toont)* |

Controleer of het record zichtbaar is (`dig +short TXT _acme-challenge.mail.makertim.nl`) en druk dan pas op Enter.
Het record mag daarna weg.

### Vernieuwen (handwerk!)

Een handmatig certificaat verlengt **niet** automatisch. Het is 90 dagen geldig; certbot verlengt pas als er minder
dan 30 dagen over zijn. Zet daarom zelf een herinnering, bijvoorbeeld 60 dagen na uitgifte.

```sh
docker compose run --rm certbot certificates   # toont de vervaldatum
docker compose run --rm certbot                # verlengen: zelfde stappen als hierboven, met een nieuwe TXT-waarde
docker compose restart mailserver
```

Verloopt het certificaat, dan weigeren mailclients (IMAP/SMTP) de verbinding.

## 3. Starten

```sh
docker compose up -d
docker compose logs -f mailserver
```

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
