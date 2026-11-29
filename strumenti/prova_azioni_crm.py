#!/usr/bin/env python3
"""prova_azioni_crm.py - prova della coda di Taccuino Plus (azioni_crm.py) con un Dynamics finto: niente rete."""
import sys, json, tempfile, uuid
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import azioni_crm as az

class CRMFinto:
    CAMPI_LEAD = {"nome": "firstname", "cognome": "lastname", "argomento": "subject"}
    CAMPI_CONTATTO = {"email": "emailaddress1"}
    CAMPI_OPPORTUNITA = {"argomento": "name", "valore_stimato": "estimatedvalue", "data_chiusura_stimata": "estimatedclosedate"}
    def __init__(self): self.chiamate = []
    @staticmethod
    def _mappa(c, m): return {m[k]: v for k, v in c.items() if k in m}
    def cerca(self, p): self.chiamate.append(("cerca", p)); return [("lead", "L1", "Mario Rossi"), ("account", "A1", "Rossi Meccanica"), ("contact", "C1", "Mario")]
    def cerca_opportunita(self, t, c=None): self.chiamate.append(("opp", t, c)); return [("opportunity", "O1", "3 linee")]
    def crea_lead_da_campi(self, c): self.chiamate.append(("lead", c)); return "L9"
    def aggiorna(self, e, i, c): self.chiamate.append(("patch", e, i, c)); return i
    def squalifica_lead(self, i, m): self.chiamate.append(("squal", i, m)); return i
    def crea_opportunita(self, t, i, c): self.chiamate.append(("oppcrea", t, i, c)); return "O9"
    def chiudi_persa(self, i, m, d): self.chiamate.append(("persa", i, m)); return i
    def crea_nota(self, e, i, t, x): self.chiamate.append(("nota", e, i, t)); return "N1"
    def crea_attivita_da_campi(self, e, i, c): self.chiamate.append(("att", e, i, c)); return "T1"
    def crea_contatto(self, p, a=None): self.chiamate.append(("contatto", p.get("cognome"), a)); return "C9"
    def crea_account(self, c): self.chiamate.append(("account", c.get("ragione_sociale"))); return "A9"
    def link(self, t, i): return f"https://crm/{t}/{i}"

class M365Finto:
    def __init__(self): self.chiamate = []
    def crea_evento(self, c): self.chiamate.append(("evento", c)); return "E1", "https://outlook/E1"
    def destinatari_da_testo(self, t): return [{"nome": x.strip(), "email": x.strip()} for x in t.split(",") if "@" in x]
    def crea_bozza(self, mail, dest): self.chiamate.append(("bozza", mail, dest)); return {"id": "M1", "link": "https://outlook/M1"}

class BCFinto:
    def __init__(self): self.chiamate = []
    def crea_ordine(self, n, c): self.chiamate.append(("ordine", n, c)); return "OID", "OV-1001"

def az1(tipo, campi=None, dest=None):
    return {"id": str(uuid.uuid4()), "tipo": tipo, "riepilogo": f"prova {tipo}", "campi": campi or {}, "destinatario": dest or {}}

dati = {"formato": "argo.azioni", "versioneFormato": 1, "creata": "2026-11-28T18:40:00+01:00", "origine": "tacc",
        "azioni": [az1("lead.crea", {"nome": "Mario", "cognome": "Rossi", "argomento": "Fiera"}),
                   az1("opportunita.crea", {"argomento": "3 linee", "valore_stimato": "12.500,50"}, {"azienda": "Rossi Meccanica"}),
                   az1("opportunita.chiudi_persa", {"motivo": "problema finanziario"}, {"opportunita": "3 linee", "azienda": "Rossi"}),
                   az1("attivita.crea", {"tipo_attivita": "telefonata", "scadenza": "2027-01-28"}, {"nome": "Mario", "cognome": "Rossi"}),
                   {"id": "x", "tipo": "sconosciuto", "riepilogo": "no"}, {"tipo": "nota.crea"}]}
with tempfile.TemporaryDirectory() as d:
    open(f"{d}/{az.FILE_AZIONI}", "w").write(json.dumps(dati))
    elenco = az.azioni(d)
    assert len(elenco) == 4, len(elenco)
    assert az.quante_in_coda([(d, {})]) == 4
    crm = CRMFinto()
    assert az.esegui(elenco[0], None, crm) == ("lead", "L9", "")
    c = az.candidati(elenco[1], crm); assert [t[0] for t in c] == ["account", "contact"], c
    assert az.esegui(elenco[1], ("account", "A1"), crm) == ("opportunity", "O9", "")
    assert crm.chiamate[-1][3]["valore_stimato"] == 12500.5
    c = az.candidati(elenco[2], crm); assert c[0][0] == "opportunity", c
    az.esegui(elenco[2], c[0], crm)
    try:
        az.esegui(elenco[3], None, crm); raise SystemExit("doveva chiedere il record")
    except az.ErroreAzioni: pass
    az.esegui(elenco[3], ("lead", "L1"), crm)
    az.segna(d, elenco[0]["id"], "eseguita", record={"tipo": "lead", "id": "L9"})
    az.segna(d, elenco[1]["id"], "scartata")
    az.segna(d, elenco[2]["id"], "in_coda", campi={"motivo": "corretto"})
    assert az.quante_in_coda([(d, {})]) == 2
    assert [a for a in az.azioni(d) if a["id"] == elenco[2]["id"]][0]["campi"]["motivo"] == "corretto"
for v, atteso in (("12.500", 12500), ("12500.5", 12500.5), ("1.250.000", 1250000), ("€ 30000", 30000), (7, 7)):
    assert az._numero(v) == atteso, (v, az._numero(v))
# relazione.allega: senza relazione resta in coda con un messaggio chiaro, con la relazione diventa una nota
crm2 = CRMFinto()
rel_az = {"id": str(uuid.uuid4()), "tipo": "relazione.allega", "riepilogo": "Allegare la relazione", "campi": {"titolo": "Relazione incontro · Rossi"}}
try:
    az.esegui(rel_az, ("account", "A1"), crm2); raise SystemExit("relazione.allega senza relazione doveva fallire")
except az.ErroreAzioni as e:
    assert "Scrivi relazione" in str(e)
assert az.esegui(rel_az, ("account", "A1"), crm2, relazione="# Relazione") == ("account", "A1", "")
assert crm2.chiamate[-1] == ("nota", "account", "A1", "Relazione incontro · Rossi"), crm2.chiamate
with tempfile.TemporaryDirectory() as t:
    (Path(t) / az.FILE_AZIONI).write_text(json.dumps({"formato": "argo.azioni", "versioneFormato": 1, "riferimento": "6F1C2D7E-0B1A-4C55-9A0E-2B4D1E9F7A10", "azioni": [rel_az]}))
    assert az.riferimento(t) == "6f1c2d7e-0b1a-4c55-9a0e-2b4d1e9f7a10"
    assert [a["tipo"] for a in az.azioni(t)] == ["relazione.allega"]

# Nuovi tipi: contatto e account in Dynamics, appuntamento e bozza in Outlook, ordine in Business Central
crm3, m3, bc3 = CRMFinto(), M365Finto(), BCFinto()
assert az.esegui(az1("contatto.crea", {"nome": "Anna", "cognome": "Benzi"}), None, crm3) == ("contact", "C9", "")
assert az.esegui(az1("contatto.crea", {"nome": "Anna", "cognome": "Benzi", "cellulare": "333"}), ("account", "A1"), crm3)[1] == "C9"
assert ("contatto", "Benzi", "A1") in crm3.chiamate and ("patch", "contact", "C9", {"mobilephone": "333"}) in crm3.chiamate
assert az.esegui(az1("account.crea", {}, {"azienda": "Bottero"}), None, crm3) == ("account", "A9", "")
app = az1("appuntamento.crea", {"oggetto": "Demo", "inizio": "2026-12-03 10:00", "partecipanti": "benzi@bottero.example"})
assert az.invia_inviti(app) and not az.invia_inviti(az1("appuntamento.crea", {"inizio": "2026-12-03 10:00"}))
assert az.esegui(app, None, crm3, m365=m3) == ("evento", "E1", "https://outlook/E1")
assert az.esegui(az1("email.bozza", {"destinatari": "a@b.example", "oggetto": "Offerta", "testo": "Ciao"}), None, crm3, m365=m3)[2] == "https://outlook/M1"
assert m3.chiamate[-1][1].startswith("Oggetto: Offerta\n")
try:
    az.esegui(az1("ordine.crea", {"righe": "2 | 1000"}), None, crm3, bc=bc3); raise SystemExit("ordine senza cliente doveva fallire")
except az.ErroreAzioni: pass
assert az.esegui(az1("ordine.crea", {"righe": "2 | 1000"}), ("bc_cliente", "C0001"), crm3, bc=bc3) == ("ordine", "OV-1001", "")
assert az.link("account", "A9", crm3) == "https://crm/account/A9" and az.link("evento", "E1", crm3, "https://o") == "https://o"
import business_central as bcm
assert bcm.leggi_righe("2 | 1896-S | 120,50; 1 | Consulenza\n3|X") == [(2.0, "1896-S", 120.5), (1.0, "Consulenza", None), (3.0, "X", None)]
for male in ("", "due | X", "2 |"):
    try:
        bcm.leggi_righe(male); raise SystemExit(f"riga «{male}» doveva fallire")
    except bcm.ErroreBC: pass
assert set(az.CAMPI) == set(az.TIPI) == set(az.DESTINAZIONI)

# Il messaggio del Ponte usa un campo che si chiama {testo}: tr() non deve confonderlo con il proprio argomento
from lingua import tr
assert tr("📱 Incontro ricevuto dall'iPhone: {testo}", testo="Peppino · dettatura").endswith("Peppino · dettatura")
print("tutte le prove passate")
