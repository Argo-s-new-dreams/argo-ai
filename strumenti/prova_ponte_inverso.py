"""prova_ponte_inverso.py - Ponte inverso contro un telefono finto (stesso protocollo di Argo per Android 0.5.0).

Verifica, senza rete vera e senza telefono:
1. abbinamento inverso: il computer trova il telefono in attesa, la prova HMAC sul codice del QR è accettata,
   il dispositivo viene registrato con l'impronta del certificato del telefono;
2. un telefono che conosce un codice sbagliato non si abbina;
3. raccolta: il computer scarica l'incontro pronto, lo importa e lo segna come ricevuto sul telefono;
4. un certificato diverso da quello abbinato non riceve né dà nulla.

    python strumenti/prova_ponte_inverso.py
"""
import datetime
import hashlib
import hmac
import io
import json
import os
import ssl
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CASA = tempfile.mkdtemp(prefix="argo-prova-inverso-")
os.environ["TRASCRITTORE_HOME"] = CASA
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402

import ponte as pt  # noqa: E402
import ponte_inverso as pi  # noqa: E402


def certificato(cartella, nome):
    chiave = ec.generate_private_key(ec.SECP256R1())
    soggetto = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nome)])
    adesso = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(soggetto).issuer_name(soggetto).public_key(chiave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(adesso)
            .not_valid_after(adesso + datetime.timedelta(days=1)).sign(chiave, hashes.SHA256()))
    c, k = Path(cartella) / f"{nome}.pem", Path(cartella) / f"{nome}.key"
    c.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    k.write_bytes(chiave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    return c, k, pi.impronta_der(cert.public_bytes(serialization.Encoding.DER))


def pacchetto(id_incontro):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Argo-prova/sessione.json", json.dumps({
            "formato": "argo.sessione", "id": id_incontro, "titolo": "Incontro di prova",
            "creata": "2026-11-30T12:00:00Z", "segmenti": []}))
    return buf.getvalue()


class TelefonoFinto:
    """Come ServerTelefono.kt: attesa con codice e impronta del computer dal QR, Bearer = sha256(segreto)."""

    def __init__(self, qr, nome="Pixel di prova"):
        self.qr, self.nome = qr, nome
        self.id = str(uuid.uuid4())
        self.segreto = None
        self.incontri = {str(uuid.uuid4()): "Incontro di prova"}
        self.ricevuti = []
        self.cert, self.chiave, self.impronta = certificato(CASA, "telefono-" + self.id[:6])
        telefono = self

        class Gestore(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _r(self, codice, corpo, tipo="application/json"):
                dati = corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode()
                self.send_response(codice)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(dati)))
                self.end_headers()
                self.wfile.write(dati)

            def _ok(self):
                atteso = hashlib.sha256(telefono.segreto.encode()).hexdigest() if telefono.segreto else None
                dato = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
                return atteso and hmac.compare_digest(atteso, dato)

            def do_GET(self):
                if self.path == "/v1/stato":
                    return self._r(200, {"id": telefono.id, "nome": telefono.nome, "attesa": telefono.segreto is None})
                if not self._ok():
                    return self._r(401, {"errore": "Computer non abbinato"})
                if self.path == "/v1/incontri":
                    return self._r(200, [{"id": k, "titolo": v} for k, v in telefono.incontri.items()])
                if self.path.startswith("/v1/incontri/"):
                    return self._r(200, pacchetto(self.path.rsplit("/", 1)[1]), "application/zip")
                return self._r(404, {})

            def do_POST(self):
                corpo = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path == "/v1/abbina-inverso":
                    d = json.loads(corpo)
                    attesa = hmac.new(telefono.qr["c"].encode(), telefono.impronta.encode(), hashlib.sha256).hexdigest()
                    if not hmac.compare_digest(d["prova"], attesa) or d["impronta"] != telefono.qr["f"]:
                        return self._r(403, {"errore": "Prova non valida"})
                    telefono.segreto = d["segreto"]
                    return self._r(200, {"id": telefono.id, "nome": telefono.nome, "impronta": telefono.impronta})
                if not self._ok():
                    return self._r(401, {})
                if self.path.endswith("/ricevuto"):
                    i = self.path.split("/")[3]
                    telefono.ricevuti.append(i)
                    telefono.incontri.pop(i, None)
                    return self._r(200, {"ok": True})
                return self._r(404, {})

            def do_PUT(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                return self._r(200 if self._ok() else 401, {"ok": True})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Gestore)
        self.server.handle_error = lambda *a: None  # il computer chiude se il certificato non è quello giusto
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.cert, self.chiave)
        self.server.socket = ctx.wrap_socket(self.server.socket, server_side=True)
        self.porta = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def annuncio(self):
        return {"id": self.id, "nome": self.nome, "indirizzi": ["127.0.0.1"], "porta": self.porta,
                "attesa": self.segreto is None}


class OsservatoreFinto:
    def __init__(self, telefoni):
        self.telefoni = telefoni

    def avvia(self):
        return True

    def ferma(self):
        pass

    def elenco(self):
        return [t.annuncio() for t in self.telefoni]

    def trova(self, id_telefono):
        return [t for t in self.elenco() if t["id"] == id_telefono]


def aspetta(condizione, secondi=20):
    fine = time.time() + secondi
    while time.time() < fine:
        if condizione():
            return True
        time.sleep(0.2)
    return False


def main():
    eventi = []
    ponte = pt.Ponte("prova", notifica=lambda t, x: eventi.append((t, x)))
    pi.INTERVALLO = 1
    ponte.porta = 0
    # Telefono che ha inquadrato un QR vecchio (codice sbagliato) e telefono giusto
    sbagliato = TelefonoFinto({"c": "codice-vecchio", "f": "x" * 43}, "Telefono estraneo")
    qr = None
    telefoni = [sbagliato]
    ponte.inverso.osservatore = OsservatoreFinto(telefoni)
    ponte.avvia()
    try:
        qr = json.loads(ponte.contenuto_qr().removeprefix("argo-ponte:"))
        giusto = TelefonoFinto(qr)
        id_incontro = next(iter(giusto.incontri))
        telefoni.append(giusto)
        ponte.inverso.adesso()

        assert aspetta(lambda: giusto.segreto is not None), "abbinamento inverso non riuscito"
        assert sbagliato.segreto is None, "un telefono con un codice sbagliato si è abbinato"
        disp = [d for d in pt.dispositivi() if (d.get("telefono") or {}).get("id") == giusto.id]
        assert disp and disp[0]["telefono"]["impronta"] == giusto.impronta, "dispositivo non registrato bene"
        assert disp[0]["hash"] == hashlib.sha256(giusto.segreto.encode()).hexdigest()
        assert ("abbinato", giusto.nome) in eventi
        print("✓ abbinamento inverso (prova HMAC legata al certificato del telefono)")

        assert aspetta(lambda: id_incontro in giusto.ricevuti), "incontro non raccolto"
        assert (pt.INCONTRI / id_incontro / "sessione.json").exists(), "incontro non importato"
        print("✓ raccolta: incontro scaricato, importato e segnato come ricevuto")

        # Un altro dispositivo che si presenta con lo stesso id ma un certificato diverso non riceve nulla
        impostore = TelefonoFinto(qr, "Impostore")
        impostore.id = giusto.id
        impostore.segreto = giusto.segreto
        nuovo = str(uuid.uuid4())
        impostore.incontri = {nuovo: "Trappola"}
        telefoni[:] = [impostore]
        s = pt.core.carica_impostazioni()
        for d in s["ponte_dispositivi"]:
            if d.get("telefono"):
                d["telefono"]["indirizzi"] = []
        pt.core.salva_impostazioni(s)
        ponte.inverso.adesso()
        time.sleep(3)
        assert not (pt.INCONTRI / nuovo).exists(), "importato un incontro da un certificato diverso"
        print("✓ certificato diverso da quello abbinato: nessun dato scambiato")
        prova_onedrive(giusto, disp[0])
    finally:
        ponte.ferma()
    print("tutte le prove passate")


def prova_onedrive(telefono, dispositivo):
    """Riserva OneDrive con Graph simulato: il computer decifra, importa e cancella; un file altrui resta lì."""
    import m365
    import ponte_onedrive as po
    po.imposta(True)
    m365.configurato = lambda: True
    m365.account = lambda: "prova@esempio.it"
    id_incontro = str(uuid.uuid4())
    base = f"argo-ponte/{telefono.id}/incontri"
    buono = f"{base}/{id_incontro}.argo"
    # Cifrato «dal telefono» con l'hash del segreto, come OneDriveTelefono.cifra
    cartella = {
        f"{id_incontro}.argo": po.cifra(pacchetto(id_incontro), dispositivo["hash"], buono),
        "altrui.argo": po.cifra(pacchetto(str(uuid.uuid4())), "00" * 32, f"{base}/altrui.argo"),
    }
    cancellati = []
    po.elenco = lambda c: [{"name": n, "@microsoft.graph.downloadUrl": n} for n in cartella] if c == base else []
    po.scarica = lambda voce: cartella[voce["@microsoft.graph.downloadUrl"]]
    po.elimina = lambda percorso: cancellati.append(percorso)
    cartella = dict(reversed(list(cartella.items())))  # il file altrui per primo: non deve fermare gli altri
    arrivati = po.giro()
    assert arrivati == 1 and (pt.INCONTRI / id_incontro / "sessione.json").exists(), "incontro da OneDrive non importato"
    assert buono in cancellati, "incontro importato ma non cancellato da OneDrive"
    assert f"{base}/altrui.argo" not in cancellati, "cancellato un file che non si sa decifrare"
    print("✓ riserva OneDrive: incontro cifrato importato e cancellato, file altrui lasciato stare")


if __name__ == "__main__":
    main()
