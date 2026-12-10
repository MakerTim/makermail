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

### Nieuw domein toevoegen

1. Zet het domein in de lijst hierboven.
2. DNS-records voor het domein aanmaken (stap 1, "per maildomein").
3. Het verplichte postmaster-adres doorsturen naar een echte mailbox:
   ```sh
   docker exec mailserver setup alias add "postmaster@<domein>" tim@makertim.nl
   ```
4. DKIM-sleutel voor het nieuwe domein maken (stap 5) en het TXT-record zetten:
   ```sh
   docker exec mailserver setup config dkim domain <domein>
   ```
5. Accounts aanmaken: `docker exec -it mailserver setup email add <naam>@<domein>`.
6. Zet het domein ook in de `for`-lus van stap 4, zodat die lijst klopt bij een herinstallatie.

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
Gebruik je een relay voor uitgaande mail (zie "Uitgaande mail via een relay"), voeg dan de SPF van de relay toe:
`v=spf1 mx include:<spf-domein-van-relay> -all`. Welk `include:` erbij hoort staat in de documentatie van de relay-provider.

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

`setup config dkim domain` neemt **één** domein per keer (een komma-lijst wordt als één domeinnaam gezien).
Maak daarom per domein een sleutel:

```sh
for d in makertim.nl amstelscouting.nl h5n.nl paroba.nl scoutinghedera.nl scoutnl.nl scouttewater.nl; do
  docker exec mailserver setup config dkim domain "$d"
done
ls docker-data/dms/config/rspamd/dkim/                     # per domein: <domein>-mail.private, .public.txt, .public.dns.txt
docker compose restart mailserver
```

Zet de inhoud van elk `<domein>-mail.public.dns.txt` als TXT-record op `mail._domainkey.<domein>`.
Bestaande sleutels worden niet overschreven (je krijgt dan "Not overwriting existing files"), dus de lus opnieuw draaien kan geen kwaad.

## Uitgaande mail via een relay

Kan of wil de server niet zelf afleveren (poort 25 dicht bij je provider, geen goede reputatie van het IP),
laat dan alle uitgaande mail via een andere SMTP-server lopen. Zet in `.env`:

```sh
DEFAULT_RELAY_HOST=[smtp.provider.nl]:587
RELAY_USER=gebruikersnaam
RELAY_PASSWORD=wachtwoord
```

```sh
docker compose up -d mailserver    # nieuwe .env-waarden worden alleen bij het (her)aanmaken van de container gelezen
```

- **Poort 587** (STARTTLS) werkt direct. TLS is verplicht; zonder TLS stuurt Postfix je wachtwoord niet.
- **Poort 465** (implicit TLS) vraagt een extra regel in `docker-data/dms/config/postfix-main.cf`: `smtp_tls_wrappermode = yes`.
- De relay moet toestaan dat je verstuurt **als al je domeinen**. Veel providers laten alleen het adres van het account
  zelf toe; check dat, anders wordt mail van de andere domeinen geweigerd of herschreven.
- DKIM blijft werken: Rspamd ondertekent vóór de mail naar de relay gaat.
- Pas SPF aan voor elk domein (stap 1).

Controleren:

```sh
docker exec mailserver postconf relayhost                      # moet de relay tonen
docker compose logs -f mailserver | grep -i "relay="           # bij versturen: relay=smtp.provider.nl[...]:587, status=sent
```

### Relay per domein

Een domein kan een eigen relay krijgen. Domeinen die je hier niet opgeeft, gaan via `DEFAULT_RELAY_HOST`
(of worden direct afgeleverd als die leeg is). `RELAY_USER`/`RELAY_PASSWORD` uit `.env` blijven gelden voor de standaard-relay.

```sh
# Relay per domein: <domein> <host> [<poort>]
docker exec mailserver setup relay add-domain h5n.nl smtp.andereprovider.nl 587

# Inloggegevens per domein; laat het wachtwoord weg, dan wordt erom gevraagd (en komt het niet in je shell-history)
docker exec -it mailserver setup relay add-auth h5n.nl gebruikersnaam
```

Dit komt in `docker-data/dms/config/`:

- `postfix-relaymap.cf`: welke relay per domein, bv. `@h5n.nl [smtp.andereprovider.nl]:587`
- `postfix-sasl-password.cf`: welke inlog per domein, bv. `@h5n.nl gebruikersnaam:wachtwoord`

docker-mailserver ziet wijzigingen in die bestanden zelf; herstarten is niet nodig.

Let op:

- Een domein **helemaal niet** via een relay sturen (`setup relay exclude-domain`, of `@domein` zonder host in
  `postfix-relaymap.cf`) werkt alleen met `RELAY_HOST`, niet met `DEFAULT_RELAY_HOST`. Zodra er relay-inloggegevens zijn,
  eist Postfix bovendien TLS voor alle uitgaande mail, dus zo'n mix werkt in de praktijk zelden.
- Elk domein heeft in SPF de `include:` van **zijn eigen** relay nodig (stap 1). Laat die relay voor dat domein ook
  DKIM-ondertekenen (extra DNS-record volgens de documentatie van de provider).
- `postfix-sasl-password.cf` bevat wachtwoorden in platte tekst. Het staat niet in git (`docker-data/`), maar wel in je backups.

## 6. Mailclient

- IMAP: `mail.makertim.nl`, poort 993, SSL/TLS
- SMTP: `mail.makertim.nl`, poort 465 (SSL/TLS) of 587 (STARTTLS)
- Gebruikersnaam: volledig e-mailadres

## 7. Testen

- Stuur een mail naar het adres dat https://www.mail-tester.com geeft (doel: 10/10).
- Stuur een mail naar een Gmail-adres en bekijk "Origineel weergeven": SPF, DKIM en DMARC moeten op PASS staan.

## Backup

Alles wat ertoe doet staat in `docker-data/`. Back-up die map (bij voorkeur met de container gestopt, of met `rsync` + periodieke snapshot).
