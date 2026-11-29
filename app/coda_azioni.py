"""coda_azioni.py - finestra «📋 Azioni CRM» di Taccuino Plus: conferma sul computer delle azioni dettate a Peppino.

A sinistra le azioni in coda (da tutti gli incontri), a destra quella scelta: il record di Dynamics su cui farla
(cercato per nome, azienda, email, argomento), i campi da correggere, e i pulsanti Conferma e Scarta.
La logica sta in azioni_crm.py; qui solo l'interfaccia. Nessuna azione parte senza «Conferma».
"""
from lingua import tr

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QSplitter, QVBoxLayout, QWidget,
)

import argo_attrezzi as attrezzi
import azioni_crm as az
import crm_dynamics as crm

ICONE = {"lead.crea": "🎯", "lead.aggiorna": "🎯", "lead.squalifica": "⛔", "contatto.aggiorna": "👤",
         "opportunita.crea": "💼", "opportunita.aggiorna": "💼", "opportunita.chiudi_persa": "⛔",
         "nota.crea": "📝", "attivita.crea": "⏰", "relazione.allega": "📎", "contatto.crea": "👤",
         "account.crea": "🏢", "appuntamento.crea": "📅", "email.bozza": "✉️", "ordine.crea": "🧾"}


def tipo_record(tipo):
    nomi = {"lead": tr('Lead'), "contact": tr('Contatto'), "account": tr('Account'), "opportunity": tr('Opportunità'),
            "bc_cliente": tr('Cliente BC')}
    return nomi.get(tipo, tipo)


def etichetta_tipo(tipo):
    nomi = {"lead.crea": tr('Nuovo lead'), "lead.aggiorna": tr('Aggiorna lead'), "lead.squalifica": tr('Squalifica lead'),
            "contatto.aggiorna": tr('Aggiorna contatto'), "opportunita.crea": tr('Nuova opportunità'),
            "opportunita.aggiorna": tr('Aggiorna opportunità'),
            "opportunita.chiudi_persa": tr('Chiudi opportunità come persa'), "nota.crea": tr('Nota'),
            "attivita.crea": tr('Attività'), "relazione.allega": tr('Allega la relazione dell\'incontro'),
            "contatto.crea": tr('Nuovo contatto'), "account.crea": tr('Nuovo account'),
            "appuntamento.crea": tr('Appuntamento in Outlook'), "email.bozza": tr('Bozza di mail in Outlook'),
            "ordine.crea": tr('Ordine di vendita in Business Central')}
    return nomi.get(tipo, tipo)


def etichetta_campo(campo):
    nomi = {"nome": tr('Nome'), "cognome": tr('Cognome'), "azienda": tr('Azienda'), "ruolo": tr('Ruolo'),
            "email": tr('Email'), "telefono": tr('Telefono'), "cellulare": tr('Cellulare'),
            "argomento": tr('Argomento'), "descrizione": tr('Descrizione'), "motivo": tr('Motivo'),
            "valore_stimato": tr('Valore stimato (€)'), "data_chiusura_stimata": tr('Chiusura stimata (AAAA-MM-GG)'),
            "titolo": tr('Titolo'), "testo": tr('Testo'), "tipo_attivita": tr('Tipo (telefonata o task)'),
            "oggetto": tr('Oggetto'), "scadenza": tr('Scadenza (AAAA-MM-GG)'),
            "ragione_sociale": tr('Ragione sociale'), "sito": tr('Sito'), "citta": tr('Città'),
            "inizio": tr('Inizio (AAAA-MM-GG HH:MM)'), "durata_minuti": tr('Durata (minuti)'), "luogo": tr('Luogo'),
            "partecipanti": tr('Partecipanti (email)'), "note": tr('Note'), "destinatari": tr('Destinatari (email)'),
            "righe": tr('Righe (quantità | articolo | prezzo; …)'), "data_consegna": tr('Consegna richiesta (AAAA-MM-GG)'),
            "riferimento_cliente": tr('Riferimento del cliente')}
    return nomi.get(campo, campo)


class DialogoCoda(QDialog):
    def __init__(self, incontri, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Azioni CRM · Taccuino Plus'))
        self.resize(980, 640)
        self.voci = az.coda(incontri)
        self.candidati = {}  # id azione → [(tipo, id, descrizione)]
        self.lavoro = None

        lay = QVBoxLayout(self)
        intro = QLabel(tr("Le azioni che hai dettato a Peppino sul telefono. Per ognuna scegli il record giusto (Dynamics o Business Central), correggi se serve e conferma: niente parte prima di «Conferma». Dynamics: {ambiente}.", ambiente=crm.ambiente() or "—"))
        intro.setWordWrap(True)
        lay.addWidget(intro)

        divisore = QSplitter(Qt.Horizontal)
        self.elenco = QListWidget()
        self.elenco.currentRowChanged.connect(self._mostra)
        divisore.addWidget(self.elenco)

        destra = QWidget()
        dl = QVBoxLayout(destra)
        self.l_titolo = QLabel("")
        self.l_titolo.setWordWrap(True)
        self.l_titolo.setTextFormat(Qt.RichText)
        dl.addWidget(self.l_titolo)
        self.l_frase = QLabel("")
        self.l_frase.setWordWrap(True)
        self.l_frase.setProperty("ruolo", "tenue")
        dl.addWidget(self.l_frase)
        self.riga_record = QWidget()
        rr = QHBoxLayout(self.riga_record)
        rr.setContentsMargins(0, 0, 0, 0)
        self.l_record = QLabel(tr('Record in Dynamics:'))
        rr.addWidget(self.l_record)
        self.c_record = QComboBox()
        rr.addWidget(self.c_record, 1)
        self.b_cerca = QPushButton(tr('🔍 Cerca di nuovo'))
        self.b_cerca.clicked.connect(lambda: self._cerca(forza=True))
        rr.addWidget(self.b_cerca)
        dl.addWidget(self.riga_record)
        self.forma = QFormLayout()
        dl.addLayout(self.forma)
        self.campi = {}
        self.l_avviso = QLabel("")
        self.l_avviso.setWordWrap(True)
        dl.addWidget(self.l_avviso)
        dl.addStretch()
        pulsanti = QHBoxLayout()
        self.b_conferma = QPushButton(tr('✓ Conferma ed esegui'))
        self.b_conferma.setProperty("primario", True)
        self.b_conferma.clicked.connect(self.conferma)
        pulsanti.addWidget(self.b_conferma)
        self.b_salva = QPushButton(tr('Salva correzioni'))
        self.b_salva.clicked.connect(self.salva)
        pulsanti.addWidget(self.b_salva)
        pulsanti.addStretch()
        self.b_scarta = QPushButton(tr('Scarta'))
        self.b_scarta.clicked.connect(self.scarta)
        pulsanti.addWidget(self.b_scarta)
        dl.addLayout(pulsanti)
        divisore.addWidget(destra)
        divisore.setSizes([360, 620])
        lay.addWidget(divisore, 1)

        self.l_stato = QLabel("")
        self.l_stato.setWordWrap(True)
        self.l_stato.setProperty("ruolo", "tenue")
        lay.addWidget(self.l_stato)
        riga = QHBoxLayout()
        riga.addStretch()
        b_chiudi = QPushButton(tr('Chiudi'))
        b_chiudi.clicked.connect(self.accept)
        riga.addWidget(b_chiudi)
        lay.addLayout(riga)
        self._riempi()

    # -- elenco
    def _riempi(self):
        self.elenco.clear()
        for cartella, sessione, a in self.voci:
            testo = f"{ICONE.get(a['tipo'], '•')} {a['riepilogo']}"
            if a["stato"] == "errore":
                testo = "⚠️ " + testo
            voce = QListWidgetItem(testo)
            voce.setToolTip(tr('Dall\'incontro «{titolo}»', titolo=sessione.get("titolo", "")))
            self.elenco.addItem(voce)
        vuota = not self.voci
        for w in (self.b_conferma, self.b_salva, self.b_scarta, self.riga_record):
            w.setEnabled(not vuota)
        if vuota:
            self.l_titolo.setText(tr('<b>Nessuna azione in coda.</b>'))
            self.l_frase.setText(tr('Le azioni arrivano dal telefono insieme ai dialoghi con Peppino, col Ponte o con «Importa pacchetto…».'))
            self._svuota_campi()
        else:
            self.elenco.setCurrentRow(0)

    def _corrente(self):
        r = self.elenco.currentRow()
        return self.voci[r] if 0 <= r < len(self.voci) else (None, None, None)

    def _svuota_campi(self):
        while self.forma.rowCount():
            self.forma.removeRow(0)
        self.campi = {}

    def _mostra(self, _riga=None):
        _cartella, sessione, a = self._corrente()
        self._svuota_campi()
        if not a:
            return
        self.l_titolo.setText(f"<b>{etichetta_tipo(a['tipo'])}</b> · {a['riepilogo']}")
        dettagli = []
        if a.get("frase"):
            dettagli.append(tr('Detto: «{frase}»', frase=a["frase"]))
        dettagli.append(tr('Incontro: {titolo}', titolo=sessione.get("titolo", "")))
        self.l_frase.setText("\n".join(dettagli))
        for campo in az.CAMPI[a["tipo"]]:
            e = QLineEdit(str(a["campi"].get(campo, "")))
            self.campi[campo] = e
            self.forma.addRow(etichetta_campo(campo) + ":", e)
        avvisi = []
        if a["tipo"] in az.IRREVERSIBILI:
            avvisi.append(tr('⚠️ Questa azione non si annulla da Argo: controlla il record prima di confermare.'))
        if az.invia_inviti(a):
            avvisi.append(tr('✉️ Con dei partecipanti Outlook manda loro l\'invito appena confermi.'))
        if a["tipo"] == "ordine.crea":
            avvisi.append(tr('L\'ordine nasce aperto, non registrato: lo controlli e lo rilasci in Business Central.'))
        if a["stato"] == "errore":
            avvisi.append(tr('⚠️ Ultimo tentativo non riuscito: {errore}', errore=a["esito"].get("errore", "")))
        self.l_avviso.setText("\n".join(avvisi))
        serve_record = az.DESTINAZIONI[a["tipo"]] is not None
        self.riga_record.setVisible(serve_record)
        self.l_record.setText(tr('Cliente in Business Central:') if a["tipo"] == "ordine.crea" else tr('Record in Dynamics:'))
        if serve_record:
            self._cerca()

    # -- ricerca del record
    def _cerca(self, forza=False):
        _c, _s, a = self._corrente()
        if not a or self.lavoro:
            return
        if a["id"] in self.candidati and not forza:
            return self._proponi(a)
        self.c_record.clear()
        self.c_record.addItem(tr('⏳ Cerco…'), None)
        self.c_record.setEnabled(False)
        self.b_conferma.setEnabled(False)

        def fn(_lav):
            return a["id"], az.candidati(a, crm)

        self.lavoro = attrezzi.Lavoro(fn, self)
        self.lavoro.sig_fine.connect(self._trovati)
        self.lavoro.sig_errore.connect(self._errore_ricerca)
        self.lavoro.start()

    def _trovati(self, risultato):
        self.lavoro = None
        id_azione, trovati = risultato
        self.candidati[id_azione] = trovati
        _c, _s, a = self._corrente()
        if a and a["id"] == id_azione:
            self._proponi(a)

    def _errore_ricerca(self, errore):
        self.lavoro = None
        self.c_record.clear()
        self.c_record.addItem(tr('Ricerca non riuscita'), None)
        self.l_stato.setText(f"⚠️ {errore}")

    def _proponi(self, a):
        self.c_record.clear()
        trovati = self.candidati.get(a["id"], [])
        for tipo, id_record, descrizione in trovati:
            self.c_record.addItem(f"{tipo_record(tipo)} · {descrizione}", (tipo, id_record))
        facoltativo = a["tipo"] in az.FACOLTATIVA
        if facoltativo:
            self.c_record.addItem(tr('— nessun account —'), None)
        if not trovati and not facoltativo:
            self.c_record.addItem(tr('Nessun record trovato: correggi il nome o scarta'), None)
        self.c_record.setEnabled(bool(trovati) or facoltativo)
        self.b_conferma.setEnabled(bool(trovati) or facoltativo)

    # -- azioni dell'utente
    def _campi_correnti(self):
        """Campi mostrati (come li ha lasciati l'utente) più quelli non mostrati, es. l'origine «fiera» del lead."""
        _c, _s, a = self._corrente()
        nascosti = {k: v for k, v in ((a or {}).get("campi") or {}).items() if k not in self.campi}
        return dict(nascosti, **{k: e.text().strip() for k, e in self.campi.items() if e.text().strip()})

    def salva(self):
        cartella, _s, a = self._corrente()
        if a:
            a["campi"] = self._campi_correnti()
            az.segna(cartella, a["id"], "in_coda", campi=a["campi"])
            self.l_stato.setText(tr('Correzioni salvate.'))

    def scarta(self):
        cartella, _s, a = self._corrente()
        if not a:
            return
        az.segna(cartella, a["id"], "scartata", campi=self._campi_correnti())
        self._togli_corrente(tr('Azione scartata.'))

    @staticmethod
    def _relazione(cartella):
        """Testo della relazione dell'incontro di cui si parlava con Peppino, se è già stata scritta qui."""
        import ponte
        import relazione_incontro as rel
        rif = az.riferimento(cartella)
        if not rif:
            return None
        f = ponte.INCONTRI / rif / rel.FILE_TESTO
        return rel.senza_immagini(f.read_text(encoding="utf-8")) if f.exists() else None

    def conferma(self):
        cartella, _s, a = self._corrente()
        if not a or self.lavoro:
            return
        destinazione = self.c_record.currentData() if az.DESTINAZIONI[a["tipo"]] is not None else None
        if az.DESTINAZIONI[a["tipo"]] is not None and not destinazione and a["tipo"] not in az.FACOLTATIVA:
            QMessageBox.information(self, tr('Manca il record'), tr('Scegli prima il record di Dynamics su cui fare l\'azione.'))
            return
        if a["tipo"] in az.IRREVERSIBILI and QMessageBox.question(
                self, tr('Confermi?'), tr('«{riepilogo}» non si annulla da Argo. Procedo?', riepilogo=a["riepilogo"])) != QMessageBox.Yes:
            return
        azione_vista = dict(a, campi=self._campi_correnti())
        if az.invia_inviti(azione_vista) and QMessageBox.question(
                self, tr('Confermi?'), tr('Outlook manderà l\'invito a: {chi}. Procedo?',
                                          chi=azione_vista["campi"].get("partecipanti", ""))) != QMessageBox.Yes:
            return
        azione = dict(a, campi=self._campi_correnti())
        relazione = self._relazione(cartella) if a["tipo"] == "relazione.allega" else None

        def fn(_lav):
            return az.esegui(azione, destinazione, crm, relazione=relazione)

        self.b_conferma.setEnabled(False)
        self.l_stato.setText(tr('Invio…'))
        self.lavoro = attrezzi.Lavoro(fn, self)
        self.lavoro.sig_fine.connect(lambda record: self._eseguita(cartella, azione, record))
        self.lavoro.sig_errore.connect(lambda errore: self._errore_invio(cartella, azione, errore))
        self.lavoro.start()

    def _eseguita(self, cartella, azione, record):
        self.lavoro = None
        tipo, id_record, web = record
        az.segna(cartella, azione["id"], "eseguita", campi=azione["campi"],
                 record={"tipo": tipo, "id": id_record, "link": az.link(tipo, id_record, crm, web)})
        self._togli_corrente(tr('✓ Fatto: «{riepilogo}».', riepilogo=azione["riepilogo"]))

    def _errore_invio(self, cartella, azione, errore):
        self.lavoro = None
        az.segna(cartella, azione["id"], "errore", campi=azione["campi"], errore=errore)
        self.b_conferma.setEnabled(True)
        self.l_stato.setText(f"⚠️ {errore}")
        QMessageBox.warning(self, tr('Invio non riuscito'), errore)

    def _togli_corrente(self, messaggio):
        r = self.elenco.currentRow()
        if 0 <= r < len(self.voci):
            del self.voci[r]
        self._riempi()
        if self.voci:
            self.elenco.setCurrentRow(min(r, len(self.voci) - 1))
        self.l_stato.setText(messaggio)
