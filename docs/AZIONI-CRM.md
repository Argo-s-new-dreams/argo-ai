# Azioni CRM · Peppino mette in coda, il computer conferma

Formato `argo.azioni`, versione 1. Schema: [schemi/argo.azioni.schema.json](schemi/argo.azioni.schema.json) (copia identica in `argo-ios/docs/schemi/`).

Le azioni nascono sul telefono, da un dialogo con **Peppino** (Argo Live in modalità CRM, «Peppino, prendi nota!») o, più avanti, da un plugin sul computer. **Nessuna azione arriva in Dynamics senza conferma sul computer.**

## Viaggio
1. Su iPhone Peppino salva il dialogo come incontro (`argo.sessione`, tipo `dettatura`) con accanto `azioni.json` (`argo.azioni`).
2. Il pacchetto arriva al computer come ogni incontro: Ponte (`POST /v1/incontri`) o file `.zip`.
3. Argo desktop mostra le azioni nella **coda** (*Incontri › 📋 Azioni CRM*): per ognuna si sceglie il record giusto, si correggono i campi, si conferma o si scarta.
4. L'esito resta nell'incontro in `argo-azioni.json` (stato, record, link). Un nuovo invio dello stesso incontro non lo cancella.

## Tipi di azione

| Tipo | Destinatario | Campi | In Dynamics |
|---|---|---|---|
| `lead.crea` | — | nome, cognome, azienda, ruolo, email, telefono, cellulare, argomento, descrizione, origine | `POST leads` |
| `lead.aggiorna` | lead | i campi da cambiare | `PATCH leads(id)` |
| `lead.squalifica` | lead | motivo | `PATCH leads(id)` con `statecode` 2 (Disqualified) e `statuscode` 4, nota con il motivo |
| `contatto.aggiorna` | contatto | nome, cognome, ruolo, email, telefono, cellulare | `PATCH contacts(id)` |
| `opportunita.crea` | account o contatto (il cliente) | argomento, descrizione, valore_stimato, data_chiusura_stimata | `POST opportunities` con `customerid_account` o `customerid_contact` |
| `opportunita.aggiorna` | opportunità | argomento, descrizione, valore_stimato, data_chiusura_stimata | `PATCH opportunities(id)` |
| `opportunita.chiudi_persa` | opportunità | motivo | azione `LoseOpportunity` (chiusura con `OpportunityClose`, stato 4 Canceled) |
| `nota.crea` | lead, contatto, account o opportunità | titolo, testo | `POST annotations` |
| `attivita.crea` | lead, contatto, account o opportunità | tipo_attivita (telefonata o task), oggetto, descrizione, scadenza | `POST phonecalls` o `POST tasks` con `scheduledend` |
| `relazione.allega` | lead, contatto, account o opportunità | titolo | `POST annotations` con il testo di `relazione-argo.md` dell'incontro indicato in `riferimento` (va scritta prima sul computer, con «Scrivi relazione») |

Riferimenti Microsoft: [Lead](https://learn.microsoft.com/dynamics365/developer/reference/entities/lead) (stato Disqualified e cambio di stato con `PATCH`), [Opportunity](https://learn.microsoft.com/dynamics365/developer/reference/entities/opportunity), [Opportunity Close](https://learn.microsoft.com/dynamics365/developer/reference/entities/opportunityclose) e `LoseOpportunity`.

## Regole
- Il telefono non conosce gli id di Dynamics: descrive il destinatario (nome, azienda, email, argomento). Il computer cerca e fa scegliere; senza scelta l'azione resta in coda.
- Date senza ora (`AAAA-MM-GG`); importi in euro.
- `frase` conserva il pezzo di dialogo da cui nasce l'azione: serve a capire, in coda, perché è stata proposta.
- Una squalifica o una chiusura non si annullano da Argo: la conferma lo dice.
- Tutto ciò che va a Dynamics finisce in *Cosa è uscito da questo computer*, come oggi.
