"""azioni_crm.py - Taccuino Plus: coda delle azioni CRM proposte da Peppino, da confermare sul computer.

Il telefono salva il dialogo con Peppino come incontro e accanto mette `azioni.json` (formato argo.azioni, vedi
docs/AZIONI-CRM.md). Qui le azioni diventano una coda: per ognuna l'utente sceglie il record giusto in Dynamics,
corregge i campi, conferma o scarta. L'esito resta nell'incontro in `argo-azioni.json` (un nuovo invio dello
stesso incontro non lo cancella). Nessuna azione va in Dynamics senza conferma.
"""
import json
from datetime import datetime
from pathlib import Path

FILE_AZIONI = "azioni.json"
FILE_ESITO = "argo-azioni.json"
FORMATO = "argo.azioni"

TIPI = {
    "lead.crea": "Nuovo lead",
    "lead.aggiorna": "Aggiorna lead",
    "lead.squalifica": "Squalifica lead",
    "contatto.aggiorna": "Aggiorna contatto",
    "opportunita.crea": "Nuova opportunità",
    "opportunita.aggiorna": "Aggiorna opportunità",
    "opportunita.chiudi_persa": "Chiudi opportunità come persa",
    "nota.crea": "Nota",
    "attivita.crea": "Attività",
    "relazione.allega": "Allega la relazione dell'incontro",
}
# Su quali record può andare ogni tipo (tipi di Dynamics); None = non serve un record (crea da sé)
DESTINAZIONI = {
    "lead.crea": None,
    "lead.aggiorna": ("lead",),
    "lead.squalifica": ("lead",),
    "contatto.aggiorna": ("contact",),
    "opportunita.crea": ("account", "contact"),
    "opportunita.aggiorna": ("opportunity",),
    "opportunita.chiudi_persa": ("opportunity",),
    "nota.crea": ("lead", "contact", "account", "opportunity"),
    "attivita.crea": ("lead", "contact", "account", "opportunity"),
    "relazione.allega": ("lead", "contact", "account", "opportunity"),
}
# Campi che l'utente può correggere, per tipo (nell'ordine in cui si mostrano)
CAMPI = {
    "lead.crea": ("nome", "cognome", "azienda", "ruolo", "email", "telefono", "cellulare", "argomento", "descrizione"),
    "lead.aggiorna": ("nome", "cognome", "azienda", "ruolo", "email", "telefono", "cellulare", "argomento", "descrizione"),
    "lead.squalifica": ("motivo",),
    "contatto.aggiorna": ("nome", "cognome", "ruolo", "email", "telefono", "cellulare"),
    "opportunita.crea": ("argomento", "descrizione", "valore_stimato", "data_chiusura_stimata"),
    "opportunita.aggiorna": ("argomento", "descrizione", "valore_stimato", "data_chiusura_stimata"),
    "opportunita.chiudi_persa": ("motivo",),
    "nota.crea": ("titolo", "testo"),
    "attivita.crea": ("tipo_attivita", "oggetto", "descrizione", "scadenza"),
    "relazione.allega": ("titolo",),
}
IRREVERSIBILI = {"lead.squalifica", "opportunita.chiudi_persa"}
STATI = ("in_coda", "eseguita", "scartata", "errore")


class ErroreAzioni(Exception):
    pass


# ---------------------------------------------------------------- lettura e controllo
def valida(dati):
    """Controllo leggero del formato argo.azioni v1 (senza librerie): ritorna l'elenco delle azioni valide."""
    if not isinstance(dati, dict) or dati.get("formato") != FORMATO:
        raise ErroreAzioni("Il file non è nel formato argo.azioni.")
    if dati.get("versioneFormato") != 1:
        raise ErroreAzioni(f"Versione del formato non supportata: {dati.get('versioneFormato')}")
    valide = []
    for a in dati.get("azioni") or []:
        if not isinstance(a, dict) or a.get("tipo") not in TIPI or not a.get("id") or not a.get("riepilogo"):
            continue
        campi = a.get("campi") if isinstance(a.get("campi"), dict) else {}
        a = dict(a, campi={k: v for k, v in campi.items() if isinstance(v, (str, int, float)) and str(v).strip()})
        if not isinstance(a.get("destinatario"), dict):
            a["destinatario"] = {}
        valide.append(a)
    return valide


def _leggi(percorso):
    try:
        return json.loads(Path(percorso).read_text(encoding="utf-8"))
    except Exception:
        return None


def esiti(cartella):
    return (_leggi(Path(cartella) / FILE_ESITO) or {}).get("azioni", {})


def azioni(cartella):
    """Azioni di un incontro, ciascuna con il suo stato: [dict con 'stato', 'esito'] ([] se non ce ne sono)."""
    dati = _leggi(Path(cartella) / FILE_AZIONI)
    if not dati:
        return []
    try:
        elenco = valida(dati)
    except ErroreAzioni:
        return []
    fatte = esiti(cartella)
    out = []
    for a in elenco:
        e = fatte.get(a["id"], {})
        if e.get("campi"):
            a = dict(a, campi=e["campi"])  # correzioni fatte sul computer
        out.append(dict(a, stato=e.get("stato", "in_coda"), esito=e))
    return out


def riferimento(cartella):
    """Id dell'incontro registrato di cui si parlava con Peppino (campo «riferimento» di azioni.json), o None."""
    dati = _leggi(Path(cartella) / FILE_AZIONI) or {}
    rif = dati.get("riferimento")
    return str(rif).lower() if rif else None


def coda(incontri):
    """Tutte le azioni ancora da confermare. `incontri` = [(cartella, sessione)] come ponte.elenco_incontri()."""
    out = []
    for cartella, sessione in incontri:
        for a in azioni(cartella):
            if a["stato"] in ("in_coda", "errore"):
                out.append((Path(cartella), sessione, a))
    return out


def quante_in_coda(incontri):
    return len(coda(incontri))


# ---------------------------------------------------------------- stato
def segna(cartella, id_azione, stato, **altro):
    """Salva lo stato di un'azione in argo-azioni.json (con data e ora)."""
    if stato not in STATI:
        raise ValueError(stato)
    percorso = Path(cartella) / FILE_ESITO
    dati = _leggi(percorso) or {"formato": "argo.azioni.esito", "versioneFormato": 1, "azioni": {}}
    voce = dati["azioni"].get(id_azione, {})
    voce.update(altro, stato=stato, quando=datetime.now().strftime("%Y-%m-%d %H:%M"))
    dati["azioni"][id_azione] = voce
    percorso.write_text(json.dumps(dati, ensure_ascii=False, indent=2), encoding="utf-8")
    return voce


# ---------------------------------------------------------------- ricerca del destinatario
def candidati(azione, crm):
    """Record di Dynamics adatti all'azione: [(tipo, id, descrizione)], dal più probabile."""
    ammessi = DESTINAZIONI[azione["tipo"]]
    if ammessi is None:
        return []
    d = azione.get("destinatario") or {}
    trovati = []
    if any(d.get(k) for k in ("email", "cognome", "azienda", "nome")):
        persona = {"nome": d.get("nome"), "cognome": d.get("cognome"), "email": d.get("email"), "azienda": d.get("azienda")}
        trovati += [t for t in crm.cerca(persona) if t[0] in ammessi]
    if "opportunity" in ammessi:
        clienti = [t[1] for t in trovati if t[0] == "account"]
        opp = crm.cerca_opportunita(d.get("opportunita") or "", clienti[0] if clienti else None)
        if not opp and d.get("opportunita"):
            opp = crm.cerca_opportunita(d["opportunita"])
        altri = [t for t in trovati if t[0] in ammessi and t[0] != "opportunity"]
        # In cima le opportunità solo se l'azione parla di un'opportunità; altrimenti prima persone e aziende
        trovati = opp + altri if (azione["tipo"].startswith("opportunita") or d.get("opportunita")) else altri + opp
    visti, unici = set(), []
    for t in trovati:
        if t[1] not in visti:
            visti.add(t[1])
            unici.append(t)
    return unici


# ---------------------------------------------------------------- esecuzione
def _numero(v):
    """Importo da testo: «12.500», «12.500,50», «12500.5», «30 mila» no (va scritto in cifre)."""
    try:
        if not isinstance(v, str):
            return float(v)
        t = v.replace("€", "").replace(" ", "").strip()
        if "," in t:  # scrittura italiana: punto per le migliaia, virgola per i decimali
            t = t.replace(".", "").replace(",", ".")
        elif t.count(".") > 1 or (t.count(".") == 1 and len(t.split(".")[1]) == 3):
            t = t.replace(".", "")  # 12.500 o 1.250.000
        return float(t)
    except (TypeError, ValueError):
        raise ErroreAzioni(f"Valore non numerico: {v}") from None


def esegui(azione, destinazione, crm, relazione=None):
    """Esegue l'azione in Dynamics. destinazione = (tipo, id) del record scelto, o None per lead.crea.
    relazione = testo della relazione dell'incontro di riferimento (solo per relazione.allega).
    Ritorna (tipo, id) del record su cui si è agito."""
    tipo = azione["tipo"]
    campi = dict(azione.get("campi") or {})
    ammessi = DESTINAZIONI[tipo]
    if ammessi is not None:
        if not destinazione or destinazione[0] not in ammessi:
            raise ErroreAzioni("Scegli prima il record di Dynamics su cui fare l'azione.")
        entita, id_record = destinazione[0], destinazione[1]
    if "valore_stimato" in campi:
        campi["valore_stimato"] = _numero(campi["valore_stimato"])

    if tipo == "lead.crea":
        return "lead", crm.crea_lead_da_campi(campi)
    if tipo == "lead.aggiorna":
        return entita, crm.aggiorna(entita, id_record, crm._mappa(campi, crm.CAMPI_LEAD))
    if tipo == "lead.squalifica":
        return entita, crm.squalifica_lead(id_record, campi.get("motivo", ""))
    if tipo == "contatto.aggiorna":
        return entita, crm.aggiorna(entita, id_record, crm._mappa(campi, crm.CAMPI_CONTATTO))
    if tipo == "opportunita.crea":
        return "opportunity", crm.crea_opportunita(entita, id_record, campi)
    if tipo == "opportunita.aggiorna":
        return entita, crm.aggiorna(entita, id_record, crm._mappa(campi, crm.CAMPI_OPPORTUNITA))
    if tipo == "opportunita.chiudi_persa":
        return entita, crm.chiudi_persa(id_record, campi.get("motivo", ""), datetime.now().strftime("%Y-%m-%d"))
    if tipo == "nota.crea":
        crm.crea_nota(entita, id_record, campi.get("titolo") or azione["riepilogo"], campi.get("testo") or azione["riepilogo"])
        return entita, id_record
    if tipo == "relazione.allega":
        if not relazione:
            raise ErroreAzioni("La relazione di questo incontro non c'è ancora su questo computer: scrivila in Incontri "
                               "(«Scrivi relazione»), poi conferma di nuovo.")
        crm.crea_nota(entita, id_record, campi.get("titolo") or azione["riepilogo"], relazione)
        return entita, id_record
    if tipo == "attivita.crea":
        crm.crea_attivita_da_campi(entita, id_record, dict(campi, oggetto=campi.get("oggetto") or azione["riepilogo"]))
        return entita, id_record
    raise ErroreAzioni(f"Tipo di azione sconosciuto: {tipo}")
