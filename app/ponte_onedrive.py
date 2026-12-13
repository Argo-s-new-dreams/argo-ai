"""ponte_onedrive.py - Riserva OneDrive del Ponte: quando telefono e computer non si vedono in rete locale.

Come funziona
- Telefono e computer usano lo stesso account Microsoft 365 e la **cartella dell'app** su OneDrive
  (permesso Files.ReadWrite.AppFolder: Argo vede solo «Applicazioni/<nome app>», non il resto di OneDrive).
- Il telefono deposita gli incontri pronti in  argo-ponte/<id telefono>/incontri/<id incontro>.argo
  e il computer, ogni minuto, li scarica, li importa e li cancella.
- Le impronte vocali NON passano mai da OneDrive, nemmeno cifrate: sono dati biometrici e viaggiano solo con il
  Ponte in rete locale (diretto o inverso).

Riservatezza
- I file sono cifrati con AES-256-GCM. La chiave = SHA-256(«argo-ponte-onedrive-v1» + hash del segreto del Ponte):
  la conoscono solo il computer e il telefono abbinati, non Microsoft. Il percorso del file è dato autenticato:
  un file spostato o rinominato non si apre.
- Formato: b"ARGO1" + nonce (12 byte) + testo cifrato con tag.
"""
import hashlib
import json
import os
import secrets
import ssl
import tempfile
import urllib.error
import urllib.parse
import urllib.request

import m365
import ponte as pt
import voci_core as core

SCOPI = ["Files.ReadWrite.AppFolder"]
RADICE = "argo-ponte"
INTESTAZIONE = b"ARGO1"


class ErroreOneDrive(Exception):
    pass


def chiave(hash_segreto_hex):
    return hashlib.sha256(b"argo-ponte-onedrive-v1" + bytes.fromhex(hash_segreto_hex)).digest()


def cifra(dati, hash_segreto_hex, percorso):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = secrets.token_bytes(12)
    return INTESTAZIONE + nonce + AESGCM(chiave(hash_segreto_hex)).encrypt(nonce, dati, percorso.encode("utf-8"))


def decifra(dati, hash_segreto_hex, percorso):
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not dati.startswith(INTESTAZIONE) or len(dati) < len(INTESTAZIONE) + 12 + 16:
        raise ErroreOneDrive("File del Ponte non riconosciuto")
    nonce = dati[len(INTESTAZIONE):len(INTESTAZIONE) + 12]
    try:
        return AESGCM(chiave(hash_segreto_hex)).decrypt(nonce, dati[len(INTESTAZIONE) + 12:], percorso.encode("utf-8"))
    except InvalidTag:
        raise ErroreOneDrive("File del Ponte non decifrabile (altro telefono o file alterato)") from None


# ---------------------------------------------------------------- impostazioni
def attiva():
    return bool(core.carica_impostazioni().get("ponte_onedrive"))


def imposta(si):
    s = core.carica_impostazioni()
    s["ponte_onedrive"] = bool(si)
    core.salva_impostazioni(s)


def dati_qr():
    """Tenant e client dell'app Entra per il telefono (solo identificativi pubblici, mai segreti)."""
    if not attiva() or not m365.configurato():
        return {}
    s = core.carica_impostazioni()
    return {"t": s["m365_tenant_id"], "a": s["m365_client_id"]}


def consenti():
    """Chiede (nel browser, interattivo) il permesso sulla cartella dell'app. Bloccante: in un thread."""
    app, cache = m365._app()
    r = app.acquire_token_interactive(m365.SCOPES + m365.SCOPI_CALENDARIO + SCOPI, prompt="select_account", timeout=300)
    m365._salva_cache(cache)
    if "access_token" not in r:
        raise ErroreOneDrive(m365._spiega(r))
    imposta(True)
    return r.get("id_token_claims", {}).get("preferred_username") or m365.account()


# ---------------------------------------------------------------- Graph
def _token():
    try:
        return m365._token(SCOPI)
    except m365.ErroreM365:
        raise ErroreOneDrive("Serve il permesso OneDrive (cartella dell'app): attiva di nuovo la riserva OneDrive.") from None


def _url(percorso, suffisso=""):
    return f"{m365.GRAPH}/me/drive/special/approot:/{urllib.parse.quote(percorso)}:{suffisso}"


def _http(metodo, url, corpo=None, tipo=None, token=True, attesa=60):
    intestazioni = {}
    if token:
        intestazioni["Authorization"] = f"Bearer {_token()}"
    if tipo:
        intestazioni["Content-Type"] = tipo
    req = urllib.request.Request(url, data=corpo, method=metodo, headers=intestazioni)
    ultimo = None
    for ctx in m365._contesti():
        try:
            with urllib.request.urlopen(req, timeout=attesa, context=ctx) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except urllib.error.URLError as e:
            if isinstance(getattr(e, "reason", None), ssl.SSLCertVerificationError):
                ultimo = e
                continue
            raise ErroreOneDrive(f"OneDrive non raggiungibile: {e.reason}") from None
    raise ErroreOneDrive(f"certificato non verificato: {ultimo}")


def elenco(cartella):
    cod, dati = _http("GET", _url(cartella, "/children?$select=name,size,@microsoft.graph.downloadUrl"))
    if cod == 404:
        return []
    if cod != 200:
        raise ErroreOneDrive(f"OneDrive ha risposto {cod}")
    return json.loads(dati).get("value", [])


def scarica(voce):
    url = voce.get("@microsoft.graph.downloadUrl")
    if not url:
        raise ErroreOneDrive("OneDrive non ha dato l'indirizzo per scaricare il file")
    cod, dati = _http("GET", url, token=False, attesa=300)  # indirizzo già autorizzato e a scadenza breve
    if cod != 200:
        raise ErroreOneDrive(f"OneDrive ha risposto {cod}")
    return dati


def carica(percorso, dati):
    import uscite
    uscite.registra("Microsoft 365 · OneDrive", "voci per il telefono, cifrate (riserva del Ponte)")
    cod, _x = _http("PUT", _url(percorso, "/content"), corpo=dati, tipo="application/octet-stream")
    if cod not in (200, 201):
        raise ErroreOneDrive(f"OneDrive ha risposto {cod}")


def elimina(percorso):
    cod, _x = _http("DELETE", _url(percorso))
    if cod not in (204, 404):
        raise ErroreOneDrive(f"OneDrive ha risposto {cod}")


# ---------------------------------------------------------------- giro
def giro(notifica=lambda _t, _x: None):
    """Un giro per tutti i telefoni con un id: incontri giù, importati e cancellati da OneDrive."""
    if not attiva() or not m365.configurato() or not m365.account():
        return 0
    arrivati = 0
    for d in pt.dispositivi():
        tel = d.get("telefono")
        if not isinstance(tel, dict) or not tel.get("id"):
            continue
        base = f"{RADICE}/{tel['id']}"
        for voce in elenco(f"{base}/incontri"):
            nome = voce.get("name", "")
            if not nome.endswith(".argo") or "/" in nome:
                continue
            percorso = f"{base}/incontri/{nome}"
            try:
                zip_dati = decifra(scarica(voce), d["hash"], percorso)
            except ErroreOneDrive:
                continue  # di un abbinamento vecchio o alterato: si lascia lì e si passa agli altri
            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False, dir=core.APP_HOME) as tmp:
                tmp.write(zip_dati)
            try:
                id_sessione, sessione = pt.importa_pacchetto(tmp.name, origine=f"{d['nome']} (OneDrive)")
            finally:
                os.unlink(tmp.name)
            elimina(percorso)
            arrivati += 1
            notifica("incontro", sessione.get("titolo", id_sessione))
    return arrivati

