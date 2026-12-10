#!/usr/bin/env python3
"""Certbot --manual hook voor de DNS-01-challenge via de TransIP REST API (v6).

Gebruik (certbot zet CERTBOT_DOMAIN en CERTBOT_VALIDATION):
    python3 transip-hook.py auth      # zet het TXT-record _acme-challenge.<domein>
    python3 transip-hook.py cleanup   # verwijdert het weer

Omgevingsvariabelen:
    TRANSIP_LOGIN                 gebruikersnaam van je TransIP-account (verplicht)
    TRANSIP_PRIVATE_KEY           de API-private-key (PEM, meerdere regels of met \\n) (verplicht)
    TRANSIP_GLOBAL_KEY            true als de key niet beperkt is tot de IP-whitelist (standaard false)
    TRANSIP_PROPAGATION_SECONDS   wachttijd na het zetten van het record (standaard 120)

Alleen standaardbibliotheek + `cryptography`; die zit al in het certbot/certbot-image.
"""

import base64
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

API = "https://api.transip.nl/v6"
TTL = 60  # kortste TTL die TransIP toestaat


def die(msg):
    print(f"transip-hook: {msg}", file=sys.stderr)
    sys.exit(1)


def env(name, default=None):
    value = os.environ.get(name) or default
    if value is None:
        die(f"{name} ontbreekt")
    return value


def call(method, path, token=None, body=None, raw=None, headers=None):
    """Doet een API-call en geeft (status, json-payload of None) terug, ook bij HTTP-fouten."""
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            status, content = resp.status, resp.read()
    except urllib.error.HTTPError as err:
        status, content = err.code, err.read()
    except urllib.error.URLError as err:
        die(f"{method} {path} mislukt: {err.reason}")
    try:
        payload = json.loads(content) if content else None
    except ValueError:
        payload = {"error": content.decode(errors="replace")}
    return status, payload


def error_of(payload):
    return (payload or {}).get("error", payload)


def get_token():
    login = env("TRANSIP_LOGIN")
    # Accepteer zowel echte regeleinden als letterlijke \n (key op één regel in .env).
    pem = env("TRANSIP_PRIVATE_KEY").replace("\\n", "\n").strip() + "\n"
    try:
        key = serialization.load_pem_private_key(pem.encode(), password=None)
    except ValueError as err:
        die(f"TRANSIP_PRIVATE_KEY is geen geldige PEM-private-key: {err}")

    # De handtekening moet over exact deze bytes gaan, dus één keer serialiseren.
    body = json.dumps({
        "login": login,
        "nonce": secrets.token_hex(16),
        "read_only": False,
        "expiration_time": "30 minutes",
        "label": f"certbot-{int(time.time())}-{secrets.token_hex(4)}",
        "global_key": env("TRANSIP_GLOBAL_KEY", "false").lower() in ("1", "true", "yes"),
    }).encode()
    signature = base64.b64encode(key.sign(body, padding.PKCS1v15(), hashes.SHA512())).decode()

    status, payload = call("POST", "/auth", raw=body, headers={"Signature": signature})
    if status not in (200, 201) or not payload or "token" not in payload:
        die(f"inloggen bij TransIP mislukt ({status}): {error_of(payload)}")
    return payload["token"]


def find_zone(token, fqdn):
    """Zoekt het langste achtervoegsel van fqdn dat als domein in het TransIP-account staat."""
    labels = fqdn.rstrip(".").split(".")
    for i in range(len(labels) - 1):
        candidate = ".".join(labels[i:])
        status, payload = call("GET", f"/domains/{candidate}", token=token)
        if status == 200:
            return candidate
        if status == 401:
            die(f"geen toegang tot de TransIP API: {error_of(payload)}")
    die(f"geen domein voor {fqdn} gevonden in dit TransIP-account")


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("auth", "cleanup"):
        die("gebruik: transip-hook.py auth|cleanup")
    action = sys.argv[1]

    fqdn = env("CERTBOT_DOMAIN").removeprefix("*.")
    validation = env("CERTBOT_VALIDATION")

    token = get_token()
    zone = find_zone(token, fqdn)
    sub = fqdn[: -len(zone)].rstrip(".")
    entry = {
        "dnsEntry": {
            "name": f"_acme-challenge.{sub}" if sub else "_acme-challenge",
            "expire": TTL,
            "type": "TXT",
            "content": validation,
        }
    }
    name = f"{entry['dnsEntry']['name']}.{zone}"

    if action == "auth":
        status, payload = call("POST", f"/domains/{zone}/dns", token=token, body=entry)
        if status not in (200, 201):
            die(f"TXT-record {name} zetten mislukt ({status}): {error_of(payload)}")
        wait = int(env("TRANSIP_PROPAGATION_SECONDS", "120"))
        print(f"transip-hook: TXT-record {name} gezet, {wait}s wachten op DNS-propagatie", file=sys.stderr)
        time.sleep(wait)
    else:
        status, payload = call("DELETE", f"/domains/{zone}/dns", token=token, body=entry)
        if status not in (200, 204, 404):
            # Opruimen mag de certificaataanvraag niet laten mislukken; alleen melden.
            print(f"transip-hook: TXT-record {name} verwijderen mislukt ({status}): {error_of(payload)}",
                  file=sys.stderr)
        else:
            print(f"transip-hook: TXT-record {name} verwijderd", file=sys.stderr)


if __name__ == "__main__":
    main()
