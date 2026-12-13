"""business_central.py - Dynamics 365 Business Central (API v2.0) per Taccuino Plus.

Accesso delegato con la stessa app Entra di Microsoft 365 (m365.py), con in più il permesso
«Dynamics 365 Business Central · Financials.ReadWrite.All» (delegato, con consenso dell'amministratore).
Argo sul computer qui SCRIVE solo ciò che l'utente conferma nella coda di Peppino: un ordine di vendita
(non registrato: si corregge o si cancella in Business Central). Le letture (clienti, articoli) servono a
scegliere il cliente e gli articoli giusti.

API: https://api.businesscentral.dynamics.com/v2.0/{tenant}/{ambiente}/api/v2.0/companies({id})/...
(learn.microsoft.com › Business Central › API v2.0: customers, items, salesOrders, salesOrderLines).
"""
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

import m365
import voci_core as core

RISORSA = "https://api.businesscentral.dynamics.com"
SCOPES = [f"{RISORSA}/Financials.ReadWrite.All"]


class ErroreBC(Exception):
    pass


# ---------------------------------------------------------------- configurazione e accesso
def impostazioni():
    s = core.carica_impostazioni()
    return (s.get("bc_ambiente") or "").strip(), (s.get("bc_societa") or "").strip()


def configurato():
    return bool(impostazioni()[0]) and m365.configurato()


def _base():
    ambiente, _ = impostazioni()
    tenant = (core.carica_impostazioni().get("m365_tenant_id") or "").strip()
    if not ambiente or not tenant:
        raise ErroreBC("Indica l'ambiente di Business Central in Impostazioni (es. «production»).")
    return f"{RISORSA}/v2.0/{tenant}/{urllib.parse.quote(ambiente)}/api/v2.0"


def accedi():
    """Accesso interattivo per il permesso su Business Central. Bloccante: va in un thread."""
    if not configurato():
        raise ErroreBC("Inserisci Client ID e Tenant ID (Microsoft 365) e l'ambiente di Business Central.")
    try:
        app, cache = m365._app()
    except m365.ErroreM365 as e:
        raise ErroreBC(str(e)) from None
    r = app.acquire_token_interactive(
        SCOPES, prompt="select_account", timeout=300,
        success_template="<html><body style='font-family:sans-serif'><h2>Argo è collegato a Business Central.</h2>"
                         "<p>Puoi chiudere questa scheda e tornare ad Argo.</p></body></html>",
        error_template="<html><body style='font-family:sans-serif'><h2>Accesso non riuscito</h2>"
                       "<p>$error: $error_description</p></body></html>")
    m365._salva_cache(cache)
    if "access_token" not in r:
        desc = r.get("error_description") or r.get("error") or ""
        if "AADSTS65001" in desc or "consent" in desc.lower():
            raise ErroreBC("Manca il consenso al permesso «Dynamics 365 Business Central · Financials.ReadWrite.All» "
                           "nell'app Entra di Argo: aggiungilo in API permissions e premi «Grant admin consent».")
        raise ErroreBC(m365._spiega(r))
    return societa()["name"]


def _token():
    try:
        app, cache = m365._app()
    except m365.ErroreM365 as e:
        raise ErroreBC(str(e)) from None
    acc = app.get_accounts()
    r = app.acquire_token_silent(SCOPES, account=acc[0]) if acc else None
    m365._salva_cache(cache)
    if not r or "access_token" not in r:
        raise ErroreBC("Business Central non collegato: Impostazioni › Business Central › Collega.")
    return r["access_token"]


def _q(testo):
    return (testo or "").replace("'", "''")


def api(metodo, percorso, corpo=None, token=None):
    """Chiamata all'API v2.0. `percorso` è relativo a .../api/v2.0/."""
    if metodo != "GET":
        import uscite
        uscite.registra("Business Central", "ordine di vendita" if "salesOrder" in percorso else "dati verso Business Central")
    url = urllib.parse.quote(f"{_base()}/{percorso.lstrip('/')}", safe=":/?&=$(),'@*!;%-._~")
    dati = json.dumps(corpo).encode("utf-8") if corpo is not None else None
    req = urllib.request.Request(url, data=dati, method=metodo, headers={
        "Authorization": f"Bearer {token or _token()}", "Accept": "application/json",
        "Content-Type": "application/json; charset=utf-8"})
    ultimo = None
    for ctx in m365._contesti():
        try:
            with urllib.request.urlopen(req, timeout=60, context=ctx) as r:
                testo = r.read().decode("utf-8")
                return json.loads(testo) if testo else {}
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
            except Exception:
                msg = ""
            if e.code == 401:
                raise ErroreBC("Accesso a Business Central scaduto o non valido: ricollega in Impostazioni.") from None
            if e.code == 403:
                raise ErroreBC(f"Business Central ha negato l'operazione (403): controlla licenza e permessi. {msg}") from None
            raise ErroreBC(f"Business Central ha risposto {e.code}: {msg or e.reason}") from None
        except urllib.error.URLError as e:
            if "CERTIFICATE_VERIFY_FAILED" in str(getattr(e, "reason", "")):
                ultimo = e
                continue
            raise ErroreBC(f"Business Central non raggiungibile: {e.reason}") from None
    raise ErroreBC(f"Certificato non verificato: {ultimo}")


_SOCIETA = {}


def societa():
    """La società indicata in Impostazioni (per nome), o l'unica dell'ambiente."""
    ambiente, nome = impostazioni()
    chiave = (ambiente, nome)
    if chiave in _SOCIETA:
        return _SOCIETA[chiave]
    elenco = api("GET", "companies?$select=id,name,displayName").get("value", [])
    if nome:
        scelte = [c for c in elenco if nome.lower() in (c.get("name", "") + " " + c.get("displayName", "")).lower()]
    else:
        scelte = elenco
    if len(scelte) != 1:
        nomi = ", ".join(c.get("name", "") for c in elenco) or "nessuna"
        raise ErroreBC(f"Indica in Impostazioni quale società di Business Central usare. Società trovate: {nomi}.")
    _SOCIETA[chiave] = scelte[0]
    return scelte[0]


def _azienda(percorso):
    return f"companies({societa()['id']})/{percorso}"


# ---------------------------------------------------------------- clienti e articoli
def cerca_clienti(testo, massimo=8):
    """Clienti per nome o numero: [("bc_cliente", numero, descrizione)]."""
    testo = (testo or "").strip()
    if not testo:
        return []
    filtro = f"contains(displayName,'{_q(testo)}') or number eq '{_q(testo)}'"
    dati = api("GET", _azienda(f"customers?$select=number,displayName,city&$filter={filtro}&$top={massimo}"))
    return [("bc_cliente", c["number"], " · ".join(x for x in (c.get("displayName"), c.get("number"), c.get("city")) if x))
            for c in dati.get("value", [])]


def articolo(testo):
    """Articolo per numero esatto, altrimenti il primo che contiene il testo nel nome."""
    testo = (testo or "").strip()
    for filtro in (f"number eq '{_q(testo)}'", f"contains(displayName,'{_q(testo)}')"):
        v = api("GET", _azienda(f"items?$select=id,number,displayName,unitPrice&$filter={filtro}&$top=2")).get("value", [])
        if len(v) == 1:
            return v[0]
        if len(v) > 1:
            raise ErroreBC(f"«{testo}» corrisponde a più articoli: scrivi il codice dell'articolo.")
    raise ErroreBC(f"Articolo «{testo}» non trovato in Business Central: correggi la riga con il codice giusto.")


# ---------------------------------------------------------------- ordine di vendita
def leggi_righe(testo):
    """Righe dell'ordine da testo: una per «;» o a capo, «quantità | articolo | prezzo» (prezzo facoltativo).
    Ritorna [(quantità, articolo, prezzo o None)]."""
    from azioni_crm import _numero
    righe = []
    for pezzo in str(testo or "").replace("\n", ";").split(";"):
        parti = [p.strip() for p in pezzo.split("|")]
        if not any(parti):
            continue
        if len(parti) < 2 or not parti[1]:
            raise ErroreBC(f"Riga non chiara: «{pezzo.strip()}». Scrivi «quantità | articolo | prezzo».")
        try:
            quantita = _numero(parti[0])
        except Exception:
            raise ErroreBC(f"Quantità non numerica nella riga «{pezzo.strip()}».") from None
        prezzo = _numero(parti[2]) if len(parti) > 2 and parti[2] else None
        righe.append((quantita, parti[1], prezzo))
    if not righe:
        raise ErroreBC("L'ordine non ha righe: scrivi almeno «quantità | articolo».")
    return righe


def crea_ordine(numero_cliente, campi):
    """Ordine di vendita (aperto, non registrato) con le righe confermate. Ritorna (id, numero)."""
    righe = leggi_righe(campi.get("righe"))
    articoli = [(q, articolo(a), p) for q, a, p in righe]  # tutti controllati prima di creare l'ordine
    corpo = {"customerNumber": numero_cliente, "orderDate": date.today().isoformat()}
    if campi.get("data_consegna"):
        corpo["requestedDeliveryDate"] = campi["data_consegna"]
    if campi.get("riferimento_cliente"):
        corpo["externalDocumentNumber"] = str(campi["riferimento_cliente"])[:35]
    ordine = api("POST", _azienda("salesOrders"), corpo)
    percorso = _azienda(f"salesOrders({ordine['id']})/salesOrderLines")
    for quantita, art, prezzo in articoli:
        riga = {"lineType": "Item", "itemId": art["id"], "quantity": quantita}
        if prezzo is not None:
            riga["unitPrice"] = prezzo
        api("POST", percorso, riga)
    if campi.get("note"):
        api("POST", percorso, {"lineType": "Comment", "description": str(campi["note"])[:100]})
    return ordine["id"], ordine.get("number", "")
