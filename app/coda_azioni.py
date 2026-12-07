"""coda_azioni.py - finestra «📋 Azioni di Peppino» di Taccuino Plus: conferma sul computer delle azioni dettate al telefono.

Le azioni vanno in più sistemi: Dynamics 365 Sales (CRM), Outlook (calendario e posta), Business Central (ERP), e in
futuro altri (azioni_crm.SISTEMI). La finestra le raggruppa per sistema e per ognuna mostra tre passi:
1) cosa hai detto e da quale incontro, 2) dove va (il record giusto, o il calendario, o le bozze), 3) i dati da
controllare; poi Conferma ed esegui, Salva correzioni o Scarta. In alto lo stato dei collegamenti, con il link alla
sezione delle Impostazioni se ne manca uno. La logica sta in azioni_crm.py; qui solo l'interfaccia.
Nessuna azione parte senza «Conferma».
"""
from lingua import tr

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSplitter,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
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


def nome_sistema(chiave):
    s = az.SISTEMI[chiave]
    return f"{s['icona']} {s['nome']} · {tr(s['ruolo'])}"


def collegato(chiave):
    """Vero se il sistema è configurato su questo computer (l'accesso vero si verifica alla conferma)."""
    try:
        if chiave == "dynamics":
            return crm.configurato()
        if chiave == "outlook":
            import m365
            return m365.configurato() and bool(m365.account())
        if chiave == "business_central":
            import business_central as bc
            return bc.configurato()
    except Exception:
        return False
    return False


def dove(azione):
    """Il passo «dove va» per le azioni che non scelgono un record."""
    tipo = azione["tipo"]
    if tipo == "appuntamento.crea":
        return tr('Nel tuo calendario di Outlook.')
    if tipo == "email.bozza":
        return tr('Tra le bozze di Outlook: non parte da sola.')
    if tipo in ("lead.crea", "account.crea"):
        return tr('Un record nuovo in Dynamics.')
    return ""


class DialogoCoda(QDialog):
    def __init__(self, incontri, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Azioni di Peppino · da confermare'))
        self.resize(1080, 700)
        self.voci = az.coda(incontri)
        self.candidati = {}  # id azione → [(tipo, id, descrizione)]
        self.lavoro = None
        self.indice = -1
        self.stato_sistemi = {k: collegato(k) for k in az.SISTEMI}

        lay = QVBoxLayout(self)
        intro = QLabel(tr("Le azioni che hai dettato a Peppino sul telefono, divise per dove vanno. Per ognuna controlla dove va e i dati, poi «Conferma ed esegui»: prima di allora non parte niente."))
        intro.setWordWrap(True)
        lay.addWidget(intro)

        # Collegamenti: uno per sistema, con il link alle Impostazioni se manca
        self.l_collegamenti = QLabel("")
        self.l_collegamenti.setWordWrap(True)
        self.l_collegamenti.setTextFormat(Qt.RichText)
        self.l_collegamenti.linkActivated.connect(self._vai_a_impostazioni)
        lay.addWidget(self.l_collegamenti)

        riga_filtro = QHBoxLayout()
        riga_filtro.addWidget(QLabel(tr('Mostra:')))
        self.c_filtro = QComboBox()
        self.c_filtro.addItem(tr('Tutte le azioni'), None)
        for chiave in az.SISTEMI:
            self.c_filtro.addItem(nome_sistema(chiave), chiave)
        self.c_filtro.currentIndexChanged.connect(lambda _i: self._riempi())
        riga_filtro.addWidget(self.c_filtro)
        riga_filtro.addStretch()
        lay.addLayout(riga_filtro)

        divisore = QSplitter(Qt.Horizontal)
        self.albero = QTreeWidget()
        self.albero.setHeaderHidden(True)
        self.albero.setRootIsDecorated(False)
        self.albero.setIndentation(12)
        self.albero.currentItemChanged.connect(lambda nuovo, _v: self._scelta(nuovo))
        divisore.addWidget(self.albero)

        destra = QFrame()
        destra.setProperty("ruolo", "scheda")
        dl = QVBoxLayout(destra)
        dl.setContentsMargins(16, 14, 16, 14)
        self.l_titolo = QLabel("")
        self.l_titolo.setWordWrap(True)
        self.l_titolo.setTextFormat(Qt.RichText)
        dl.addWidget(self.l_titolo)

        self.t_cosa = QLabel(tr('1 · COSA HAI DETTO'))
        self.t_cosa.setProperty("ruolo", "sezione")
        dl.addWidget(self.t_cosa)
        self.l_frase = QLabel("")
        self.l_frase.setWordWrap(True)
        dl.addWidget(self.l_frase)
        self.l_origine = QLabel("")
        self.l_origine.setWordWrap(True)
        self.l_origine.setProperty("ruolo", "tenue")
        dl.addWidget(self.l_origine)

        self.t_dove = QLabel(tr('2 · DOVE VA'))
        self.t_dove.setProperty("ruolo", "sezione")
        dl.addWidget(self.t_dove)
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
        self.l_dove = QLabel("")
        self.l_dove.setWordWrap(True)
        dl.addWidget(self.l_dove)

        self.t_dati = QLabel(tr('3 · DATI DA CONTROLLARE'))
        self.t_dati.setProperty("ruolo", "sezione")
        dl.addWidget(self.t_dati)
        self.forma = QFormLayout()
        dl.addLayout(self.forma)
        self.campi = {}
        self.l_avviso = QLabel("")
        self.l_avviso.setWordWrap(True)
        self.l_avviso.setTextFormat(Qt.RichText)
        self.l_avviso.linkActivated.connect(self._vai_a_impostazioni)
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
        divisore.setSizes([380, 700])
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
        self._mostra_collegamenti()
        self._riempi()

    # -- collegamenti
    def _mostra_collegamenti(self):
        parti = []
        for chiave, s in az.SISTEMI.items():
            n = sum(1 for _c, _s, a in self.voci if az.sistema(a["tipo"]) == chiave)
            if self.stato_sistemi[chiave]:
                stato = tr('✅ collegato')
            else:
                stato = tr("⚠️ <a href='{sezione}'>da collegare</a>", sezione=s["sezione"])
            parti.append(f"{s['icona']} <b>{s['nome']}</b> ({n}) {stato}")
        self.l_collegamenti.setText(" &nbsp;·&nbsp; ".join(parti))

    def _vai_a_impostazioni(self, sezione):
        finestra = self.parent().window() if self.parent() else None
        if finestra and hasattr(finestra, "vai_a_impostazioni"):
            self.accept()
            finestra.vai_a_impostazioni(sezione)

    # -- elenco raggruppato per sistema
    def _riempi(self, scegli=None):
        self.albero.blockSignals(True)
        self.albero.clear()
        filtro = self.c_filtro.currentData()
        primo = scelto = None
        for chiave in az.SISTEMI:
            if filtro and chiave != filtro:
                continue
            indici = [i for i, (_c, _s, a) in enumerate(self.voci) if az.sistema(a["tipo"]) == chiave]
            if not indici:
                continue
            gruppo = QTreeWidgetItem([f"{nome_sistema(chiave)} ({len(indici)})"])
            gruppo.setFlags(Qt.ItemIsEnabled)
            carattere = gruppo.font(0)
            carattere.setBold(True)
            gruppo.setFont(0, carattere)
            self.albero.addTopLevelItem(gruppo)
            for i in indici:
                _c, sessione, a = self.voci[i]
                testo = f"{ICONE.get(a['tipo'], '•')} {a['riepilogo']}"
                if a["stato"] == "errore":
                    testo = "⚠️ " + testo
                voce = QTreeWidgetItem([testo])
                voce.setData(0, Qt.UserRole, i)
                voce.setToolTip(0, tr('{tipo} · dall\'incontro «{titolo}»', tipo=etichetta_tipo(a["tipo"]),
                                      titolo=sessione.get("titolo", "")))
                gruppo.addChild(voce)
                primo = primo or voce
                if i == scegli:
                    scelto = voce
            gruppo.setExpanded(True)
        self.albero.blockSignals(False)
        vuota = primo is None
        for w in (self.b_conferma, self.b_salva, self.b_scarta):
            w.setEnabled(not vuota)
        if vuota:
            self.indice = -1
            self._nascondi_passi(True)
            self.l_titolo.setText(tr('<b>Nessuna azione in coda.</b>') if not self.voci else tr('<b>Nessuna azione per questo sistema.</b>'))
            self.l_frase.setText(tr('Le azioni arrivano dal telefono insieme ai dialoghi con Peppino, col Ponte o con «Importa pacchetto…».'))
            self._svuota_campi()
        else:
            self.albero.setCurrentItem(scelto or primo)
            self._scelta(scelto or primo)

    def _nascondi_passi(self, nascondi):
        for w in (self.t_cosa, self.l_origine, self.t_dove, self.riga_record, self.l_dove, self.t_dati, self.l_avviso):
            w.setVisible(not nascondi)

    def _corrente(self):
        return self.voci[self.indice] if 0 <= self.indice < len(self.voci) else (None, None, None)

    def _svuota_campi(self):
        while self.forma.rowCount():
            self.forma.removeRow(0)
        self.campi = {}

    def _scelta(self, voce):
        i = voce.data(0, Qt.UserRole) if voce else None
        if i is None:
            return
        self.indice = i
        self._mostra()

    def _mostra(self):
        _cartella, sessione, a = self._corrente()
        self._svuota_campi()
        if not a:
            return
        self._nascondi_passi(False)
        chiave = az.sistema(a["tipo"])
        self.l_titolo.setText(f"<span style='font-size:17px'><b>{ICONE.get(a['tipo'], '•')} {etichetta_tipo(a['tipo'])}</b></span>"
                              f"<br>{a['riepilogo']}")
        self.l_frase.setText(f"«{a['frase']}»" if a.get("frase") else tr('(nessuna frase registrata)'))
        self.l_origine.setText(tr('Dall\'incontro «{titolo}» · va in {sistema}', titolo=sessione.get("titolo", ""),
                                  sistema=az.SISTEMI[chiave]["nome"]))
        for campo in az.CAMPI[a["tipo"]]:
            e = QLineEdit(str(a["campi"].get(campo, "")))
            self.campi[campo] = e
            self.forma.addRow(etichetta_campo(campo) + ":", e)
        self.t_dati.setVisible(bool(self.campi))
        avvisi = []
        if not self.stato_sistemi[chiave]:
            avvisi.append(tr("⚠️ {nome} non è collegato su questo computer: <a href='{sezione}'>collegalo nelle Impostazioni</a>, poi riapri questa finestra.",
                             nome=az.SISTEMI[chiave]["nome"], sezione=az.SISTEMI[chiave]["sezione"]))
        if a["tipo"] in az.IRREVERSIBILI:
            avvisi.append(tr('⚠️ Questa azione non si annulla da Argo: controlla il record prima di confermare.'))
        if az.invia_inviti(a):
            avvisi.append(tr('✉️ Con dei partecipanti Outlook manda loro l\'invito appena confermi.'))
        if a["tipo"] == "ordine.crea":
            avvisi.append(tr('L\'ordine nasce aperto, non registrato: lo controlli e lo rilasci in Business Central.'))
        if a["stato"] == "errore":
            avvisi.append(tr('⚠️ Ultimo tentativo non riuscito: {errore}', errore=a["esito"].get("errore", "")))
        self.l_avviso.setText("<br>".join(avvisi))
        self.b_conferma.setText(tr('✓ Conferma ed esegui in {sistema}', sistema=az.SISTEMI[chiave]["nome"]))
        self.b_conferma.setEnabled(self.stato_sistemi[chiave])
        serve_record = az.DESTINAZIONI[a["tipo"]] is not None
        self.riga_record.setVisible(serve_record)
        self.l_dove.setText(dove(a))
        self.l_dove.setVisible(not serve_record)
        self.l_record.setText(tr('Cliente in Business Central:') if a["tipo"] == "ordine.crea" else tr('Record in Dynamics:'))
        if serve_record and self.stato_sistemi[chiave]:
            self._cerca()
        elif serve_record:
            self.c_record.clear()
            self.c_record.addItem(tr('Collega prima {nome}', nome=az.SISTEMI[chiave]["nome"]), None)
            self.c_record.setEnabled(False)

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
            QMessageBox.information(self, tr('Manca il record'), tr('Scegli prima il record su cui fare l\'azione.'))
            return
        if a["tipo"] in az.IRREVERSIBILI and QMessageBox.question(
                self, tr('Confermi?'), tr('«{riepilogo}» non si annulla da Argo. Procedo?', riepilogo=a["riepilogo"])) != QMessageBox.Yes:
            return
        azione = dict(a, campi=self._campi_correnti())
        if az.invia_inviti(azione) and QMessageBox.question(
                self, tr('Confermi?'), tr('Outlook manderà l\'invito a: {chi}. Procedo?',
                                          chi=azione["campi"].get("partecipanti", ""))) != QMessageBox.Yes:
            return
        relazione = self._relazione(cartella) if a["tipo"] == "relazione.allega" else None

        def fn(_lav):
            return az.esegui(azione, destinazione, crm, relazione=relazione)

        self.b_conferma.setEnabled(False)
        self.l_stato.setText(tr('Invio a {sistema}…', sistema=az.SISTEMI[az.sistema(a["tipo"])]["nome"]))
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
        i = self.indice
        if 0 <= i < len(self.voci):
            del self.voci[i]
        self._mostra_collegamenti()
        self._riempi(scegli=min(i, len(self.voci) - 1))
        self.l_stato.setText(messaggio)
