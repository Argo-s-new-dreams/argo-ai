"""ponte_inverso.py - Ponte inverso: è il computer ad andare a prendere gli incontri sul telefono.

Perché
- Sui PC aziendali il firewall spesso blocca le connessioni in entrata e l'utente non è amministratore:
  il telefono non riesce a raggiungere il Ponte. Le connessioni in uscita, invece, di solito passano.
- Argo per Android (dalla 0.5.0), mentre è in primo piano, apre un piccolo server HTTPS in rete locale e si
  annuncia con DNS-SD («_argotelefono._tcp», id del telefono nel TXT). Il computer lo trova e apre lui la
  connessione: scarica gli incontri pronti e gli manda le voci scelte.

Sicurezza
- Il certificato del telefono è generato nel Keystore di Android; il computer lo riconosce per impronta SHA-256
  (base64url), ricevuta all'abbinamento. Un certificato diverso = un altro dispositivo: niente dati.
- Il computer si presenta con l'hash del segreto del Ponte (ciò che conserva, `ponte._hash`).
- Abbinamento senza connessioni in entrata: il telefono che ha inquadrato il QR resta «in attesa» (attesa=1 nel
  TXT). Il computer gli manda HMAC-SHA256(codice del QR, impronta del certificato che vede) e un segreto nuovo.
  Il codice non viaggia mai e la prova vale solo per quel certificato.

Servizi del telefono (v1)
  GET    /v1/stato                    → {id, nome, versione, protocollo, attesa}
  POST   /v1/abbina-inverso           {prova, segreto, impronta, nome, id} → {id, nome, impronta}
  GET    /v1/incontri                 → [{id, titolo}]             (Bearer: hash del segreto)
  GET    /v1/incontri/<id>            → pacchetto .zip (argo.sessione)
  POST   /v1/incontri/<id>/ricevuto   → {ok}
  PUT    /v1/anagrafe                 corpo: anagrafe argo.voci → {ok}
  DELETE /v1/anagrafe                 → {ok} (riconoscimento spento sul computer)
"""
import base64
import concurrent.futures
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import secrets
import socket
import ssl
import tempfile
import threading
import time

import ponte as pt
import voci_core as core

SERVIZIO_TELEFONO = "_argotelefono._tcp.local."
PORTA_TELEFONO = 47322
INTERVALLO = 20          # secondi tra un giro e l'altro di raccolta
MASSIMO_PACCHETTO = 500 * 1024 * 1024


def impronta_der(der):
    return base64.urlsafe_b64encode(hashlib.sha256(der).digest()).decode("ascii").rstrip("=")


def prova(codice, impronta_telefono):
    return hmac.new(codice.encode("utf-8"), impronta_telefono.encode("utf-8"), hashlib.sha256).hexdigest()


def _contesto():
    # Nessuna verifica della catena: l'identità del telefono è l'impronta del suo certificato, controllata dopo.
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    c.minimum_version = ssl.TLSVersion.TLSv1_2
    return c


def richiesta(host, porta, metodo, percorso, impronta=None, token=None, corpo=None, tipo=None, timeout=10):
    """Una richiesta HTTPS al telefono. Ritorna (codice, dati, impronta vista).
    Con `impronta`, se il certificato non corrisponde non si manda nulla (ErrorePonte)."""
    conn = http.client.HTTPSConnection(host, porta, timeout=timeout, context=_contesto())
    try:
        conn.connect()
        vista = impronta_der(conn.sock.getpeercert(binary_form=True))
        if impronta and not hmac.compare_digest(vista, impronta):
            raise pt.ErrorePonte("Certificato del telefono diverso da quello abbinato")
        intestazioni = {"Connection": "close"}
        if token:
            intestazioni["Authorization"] = f"Bearer {token}"
        if tipo:
            intestazioni["Content-Type"] = tipo
        conn.request(metodo, percorso, body=corpo, headers=intestazioni)
        r = conn.getresponse()
        dati = r.read(MASSIMO_PACCHETTO + 1)
        if len(dati) > MASSIMO_PACCHETTO:
            raise pt.ErrorePonte("Risposta troppo grande")
        return r.status, dati, vista
    finally:
        conn.close()


def _json(dati):
    try:
        return json.loads(dati.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}


# ---------------------------------------------------------------- ricerca dei telefoni in rete
class Osservatore:
    """Telefoni annunciati in rete locale (DNS-SD), per id. Con la libreria zeroconf; senza, resta vuoto."""

    def __init__(self):
        self._blocco = threading.Lock()
        self._telefoni = {}   # nome servizio → {id, nome, indirizzi, porta, attesa}
        self._zc = None
        self._browser = None

    def avvia(self):
        if self._zc:
            return True
        try:
            from zeroconf import IPVersion, ServiceBrowser, Zeroconf
        except ImportError:
            return False
        try:
            self._zc = Zeroconf(ip_version=IPVersion.V4Only)
            self._browser = ServiceBrowser(self._zc, SERVIZIO_TELEFONO, handlers=[self._evento])
            return True
        except Exception:
            self._zc = None
            return False

    def ferma(self):
        if self._zc:
            try:
                self._zc.close()
            except Exception:
                pass
        self._zc = None

    def _evento(self, zeroconf, service_type, name, state_change):
        from zeroconf import ServiceStateChange
        if state_change is ServiceStateChange.Removed:
            with self._blocco:
                self._telefoni.pop(name, None)
            return
        # Risolvere in un altro thread: il gestore degli eventi non deve bloccare
        threading.Thread(target=self._risolvi, args=(name,), daemon=True).start()

    def _risolvi(self, name):
        try:
            info = self._zc.get_service_info(SERVIZIO_TELEFONO, name, timeout=3000) if self._zc else None
        except Exception:
            info = None
        if not info:
            return
        p = {k.decode("utf-8", "replace"): (v or b"").decode("utf-8", "replace") for k, v in (info.properties or {}).items()}
        voce = {"id": p.get("id", ""), "nome": name.split("._")[0], "indirizzi": info.parsed_addresses(),
                "porta": info.port, "attesa": p.get("attesa") == "1"}
        with self._blocco:
            self._telefoni[name] = voce

    def elenco(self):
        with self._blocco:
            return list(self._telefoni.values())

    def trova(self, id_telefono):
        return [t for t in self.elenco() if t["id"] and t["id"] == id_telefono]


def scansiona_sottorete(porta=PORTA_TELEFONO, timeout=0.4):
    """Indirizzi della rete locale (/24 dei propri IPv4 privati) con la porta del telefono aperta.
    Solo connessioni in uscita; si usa su richiesta o durante l'abbinamento, mai di continuo."""
    reti = set()
    for ip in pt.indirizzi_locali():
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if a.version == 4 and a.is_private:
            reti.add(ipaddress.ip_network(f"{ip}/24", strict=False))
    propri = set(pt.indirizzi_locali())
    candidati = [str(h) for r in reti for h in r.hosts() if str(h) not in propri]

    def prova_porta(h):
        try:
            with socket.create_connection((h, porta), timeout=timeout):
                return h
        except OSError:
            return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
        return [h for h in ex.map(prova_porta, candidati) if h]


# ---------------------------------------------------------------- anagrafe per il telefono
def anagrafe_per_telefono():
    """('ok', bytes) | ('spento', None) | ('nessuna', None): le voci scelte in Voci › Per telefono."""
    if not core.riconoscimento_attivo():
        return "spento", None
    scelte = core.carica_impostazioni().get("voci_iphone") or []
    if not scelte:
        return "nessuna", None
    try:
        with tempfile.TemporaryDirectory() as t:
            p, _n = core.esporta_per_iphone(os.path.join(t, "anagrafe"), scelte)
            return "ok", p.read_bytes()
    except ValueError:
        return "nessuna", None


def _aggiorna_telefono(id_dispositivo, **campi):
    s = core.carica_impostazioni()
    for d in s.get("ponte_dispositivi", []):
        if d["id"] == id_dispositivo and isinstance(d.get("telefono"), dict):
            d["telefono"].update(campi)
            if "indirizzi" in campi:
                d["ultimo_contatto"] = time.strftime("%Y-%m-%d %H:%M")
    core.salva_impostazioni(s)


# ---------------------------------------------------------------- raccolta periodica
class Raccoglitore:
    """Ogni INTERVALLO secondi prova i telefoni abbinati che hanno un server (Android): incontri giù, voci su."""

    def __init__(self, ponte):
        self.ponte = ponte
        self.osservatore = Osservatore()
        self._ferma = threading.Event()
        self._sveglia = threading.Event()
        self._thread = None
        self._attesa = None     # codice del QR in corso (abbinamento inverso)

    def avvia(self):
        if self._thread:
            return
        self.osservatore.avvia()
        self._ferma.clear()
        self._thread = threading.Thread(target=self._ciclo, name="argo-ponte-inverso", daemon=True)
        self._thread.start()

    def ferma(self):
        self._ferma.set()
        self._sveglia.set()
        self.osservatore.ferma()
        self._thread = None

    def adesso(self, scansione=False):
        """Giro subito. Con `scansione`, se la ricerca DNS-SD non basta si provano anche gli indirizzi della rete
        locale sulla porta del telefono (pulsante «Cerca i telefoni adesso»)."""
        self._scansione = scansione or getattr(self, "_scansione", False)
        self._sveglia.set()

    def cerca_abbinamento(self, codice):
        """Mentre il QR è aperto: cerca i telefoni in attesa e completa l'abbinamento da qui."""
        self._attesa = codice
        self.adesso()

    def fine_abbinamento(self):
        self._attesa = None

    def _ciclo(self):
        ultima_scansione = 0
        ultimo_onedrive = 0
        while not self._ferma.is_set():
            try:
                if self._attesa and self.ponte.codice_valido(self._attesa):
                    trovati = [t for t in self.osservatore.elenco() if t["attesa"]]
                    if not trovati and time.time() - ultima_scansione > 60:
                        ultima_scansione = time.time()
                        trovati = [{"indirizzi": [h], "porta": PORTA_TELEFONO} for h in scansiona_sottorete()]
                    for t in trovati:
                        if self._abbina(t, self._attesa):
                            self._attesa = None
                            break
                extra = []
                if getattr(self, "_scansione", False):
                    self._scansione = False
                    extra = [(h, PORTA_TELEFONO) for h in scansiona_sottorete()]
                for d in pt.dispositivi():
                    if isinstance(d.get("telefono"), dict):
                        self._raccogli(d, extra)
                if time.time() - ultimo_onedrive > 60:
                    ultimo_onedrive = time.time()
                    self._onedrive()
            except Exception:
                pass  # la raccolta non deve mai fermare Argo; si riprova al prossimo giro
            attesa = 3 if self._attesa else INTERVALLO
            self._sveglia.wait(attesa)
            self._sveglia.clear()

    def _onedrive(self):
        try:
            import ponte_onedrive
            ponte_onedrive.giro(self.ponte.notifica)
        except Exception as e:  # rete, permessi: si riprova al prossimo minuto
            self.ultimo_errore_onedrive = str(e)

    # -- abbinamento inverso
    def _abbina(self, telefono, codice):
        id_desktop, nome = pt.identita()
        mia = base64.urlsafe_b64encode(bytes.fromhex(pt.assicura_certificato())).decode("ascii").rstrip("=")
        for host in telefono["indirizzi"]:
            try:
                _c, dati, vista = richiesta(host, telefono["porta"], "GET", "/v1/stato", timeout=4)
                if not _json(dati).get("attesa"):
                    continue
                segreto = secrets.token_urlsafe(32)
                corpo = json.dumps({"prova": prova(codice, vista), "segreto": segreto, "impronta": mia,
                                    "nome": nome, "id": id_desktop}).encode("utf-8")
                cod, dati, vista2 = richiesta(host, telefono["porta"], "POST", "/v1/abbina-inverso", impronta=vista,
                                              corpo=corpo, tipo="application/json", timeout=8)
                if cod != 200:
                    continue
                risposta = _json(dati)
                nome_tel = str(risposta.get("nome") or "Telefono")
                pt.registra_dispositivo_inverso(nome_tel, segreto, {
                    "id": str(risposta.get("id", "")), "impronta": vista2, "porta": telefono["porta"],
                    "indirizzi": [host]})
                self.ponte.consuma_codice()
                self.ponte.notifica("abbinato", nome_tel)
                return True
            except (OSError, ssl.SSLError, pt.ErrorePonte, http.client.HTTPException):
                continue
        return False

    # -- raccolta
    def _raccogli(self, d, extra=()):
        tel = d["telefono"]
        token = d["hash"]
        candidati = []
        for t in self.osservatore.trova(tel.get("id")):
            candidati += [(h, t["porta"]) for h in t["indirizzi"]]
        candidati += [(h, tel.get("porta") or PORTA_TELEFONO) for h in tel.get("indirizzi", [])]
        candidati += list(extra)  # indirizzi trovati scansionando la rete: per ultimi, il certificato dice chi è
        visti = set()
        for host, porta in candidati:
            if (host, porta) in visti:
                continue
            visti.add((host, porta))
            try:
                cod, dati, _v = richiesta(host, porta, "GET", "/v1/incontri", impronta=tel["impronta"], token=token, timeout=5)
            except (OSError, ssl.SSLError, pt.ErrorePonte, http.client.HTTPException):
                continue
            if cod == 401:
                return  # il telefono non ci riconosce più (scollegato lì)
            if cod != 200:
                continue
            indirizzi = [host] + [h for h in tel.get("indirizzi", []) if h != host]
            _aggiorna_telefono(d["id"], indirizzi=indirizzi[:6], porta=porta)
            elenco = _json(dati)
            for voce in elenco if isinstance(elenco, list) else []:
                self._scarica(d, host, porta, str(voce.get("id", "")))
            self._voci(d, host, porta)
            return

    def _scarica(self, d, host, porta, id_incontro):
        tel = d["telefono"]
        if not id_incontro or "/" in id_incontro:
            return
        cod, dati, _v = richiesta(host, porta, "GET", f"/v1/incontri/{id_incontro}", impronta=tel["impronta"],
                                  token=d["hash"], timeout=120)
        if cod != 200:
            return
        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False, dir=core.APP_HOME) as tmp:
            tmp.write(dati)
        try:
            id_sessione, sessione = pt.importa_pacchetto(tmp.name, origine=d["nome"])
        finally:
            os.unlink(tmp.name)
        richiesta(host, porta, "POST", f"/v1/incontri/{id_incontro}/ricevuto", impronta=tel["impronta"],
                  token=d["hash"], corpo=b"", timeout=10)
        self.ponte.notifica("incontro", sessione.get("titolo", id_sessione))

    def _voci(self, d, host, porta):
        tel = d["telefono"]
        stato, dati = anagrafe_per_telefono()
        if stato == "ok":
            impronta = hashlib.sha256(dati).hexdigest()
            if tel.get("anagrafe") != impronta:
                cod, _x, _v = richiesta(host, porta, "PUT", "/v1/anagrafe", impronta=tel["impronta"], token=d["hash"],
                                        corpo=dati, tipo="application/json", timeout=20)
                if cod == 200:
                    _aggiorna_telefono(d["id"], anagrafe=impronta)
        elif stato == "spento" and tel.get("anagrafe") not in (None, "spento"):
            cod, _x, _v = richiesta(host, porta, "DELETE", "/v1/anagrafe", impronta=tel["impronta"], token=d["hash"],
                                    timeout=10)
            if cod == 200:
                _aggiorna_telefono(d["id"], anagrafe="spento")
