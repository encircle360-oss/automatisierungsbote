<!-- translated from docs/en/documents.md sha256 7b77ab433d50fb201e31685c002caf8fc7dfff45a681dcb82152216c3d4e0705 -->
# Paket Belege

[English](../en/documents.md)

Das Paket Belege (`automatisierungsbote/packs/documents/`) ist die Kette von einer Datei, die im Eingangsordner ankommt, bis zur Eingangsrechnung. Diese Seite beschreibt den Eingang (die Ordner, wie eine Datei zum Fall wird, zu welchem Unternehmen und welchem Tag sie gehört, wie Dateien, die zusammen ankommen, ein Fall sind, und was heute mit einer Datei geschieht) und wie die Lesungen eines Belegs zu einem Datensatz gesichert werden. Die Teile, die die festen Regeln anwenden und buchen, werden dort beschrieben, wo sie gebaut sind.

Das Paket heißt „Documents“ („Belege“ auf Deutsch). Es ist in `packs/documents/__init__.py` registriert, das in einer Funktion je Teil der Kette nennt, was der Teil erklärt (`intake_declarations` für den Eingang), sodass ein Teil hinzukommt, indem seine Funktion in `declarations` genannt wird. Heute erklärt es den Auslöser `documents.file_received` und die Faktenquelle `documents.intake`; eine Vorlage, Aktion, Prüfung oder Regel erklärt es noch nicht.

## Die Ordner

Der Eingang nutzt zwei Ordner des Dateimanagers, beide privat. Sie entstehen bei der Installation der App und, auf einer Site, die die App schon vorher hatte, durch den Patch `make_incoming_folders` bei der nächsten Migration; ein vorhandener Ordner bleibt, wie er ist.

- **Incoming Documents** (deutscher Titel „Belegeingang“) ist der Ort, an dem Dateien ankommen.
- **To Clarify** (deutscher Titel „Zu klären“) liegt darin und nimmt eine Datei auf, die der Eingang nicht einordnen konnte, mit einem Kommentar an der Datei, der den Grund nennt. Nichts darin ist ein Fall. Wer eine Datei zurück in den Eingangsordner legt, lässt sie vom nächsten Durchlauf aufnehmen.

Die Ordner sind gewöhnliche Files mit `is_folder`; die App fügt weder einen DocType noch ein Feld hinzu. Der deutsche Titel kommt aus der Übersetzung des Ordnernamens, nicht aus einem zweiten Ordner. Wird die App entfernt, nimmt sie die beiden Ordner mit, wenn nichts darin liegt, und lässt die Dokumente einer Person unangetastet.

Unter dem Eingangsordner gilt:

- ein Unterordner, der genau so heißt wie ein Unternehmen, ist der **Ordner dieses Unternehmens**;
- jeder andere Unterordner, direkt unter dem Eingangsordner oder unter dem Ordner eines Unternehmens, ist ein **Bündel** ([unten](#bündel));
- eine Datei, die im Eingangsordner oder im Ordner eines Unternehmens selbst liegt, ist ein Bündel aus einer Datei.

## Welche Datei ein Fall ist

Ein File, das in den Eingangsordner eingefügt wird, startet über das Einfüge-Ereignis (`after_insert`, [Engine](engine.md#der-hook)) eine Auswertung. Der Filter des Auslösers liest nur die eigenen Felder der Datei: Sie ist ein Fall, wenn sie kein Ordner ist, an keinem Datensatz hängt und im Eingangsordner oder darunter liegt, aber nicht in To Clarify. Die App schreibt nie in den Eingangsordner; eine Seite, die sie erzeugt, oder eine Datei, die sie an einen Datensatz hängt, hängt dort oder liegt woanders und ist daher nie ein Fall. In einem Bündelordner fragt der Filter einmal die Datenbank, um zu erfahren, ob die Datei ihr Bündel anführt.

## Unternehmen und Tag

Ein File hat weder ein Unternehmen noch ein Datum, daher berechnet der Auslöser beides.

- **Unternehmen:** das Unternehmen, in dessen Ordner die Datei liegt; sonst das eine Unternehmen, dessen Einstellungen Modellschritte erlauben. Ohne Ordner eines Unternehmens kann eine Site mit mehreren solchen Unternehmen oder mit keinem nicht sagen, zu welchem Unternehmen eine Datei gehört. Eine solche Datei wird beim Einfügen nach To Clarify verschoben, mit einem Kommentar, der den Grund nennt (`company_unknown` oder `company_none`), und es startet keine Auswertung. Legen Sie die Datei in den Ordner ihres Unternehmens oder in den Eingangsordner, sobald nur noch ein Unternehmen Modellschritte erlaubt.
- **Tag:** der Tag, an dem die Datei ankam, also an dem sie angelegt wurde. Für ihn gilt die Einstellung Auswerten ab des Unternehmens wie für jedes Dokument.

Für den Durchlauf nennt der Auslöser eine Abfrage (`Trigger.missed`): die Dateien, die ab dem Tag in Auswerten ab im Ordner des Unternehmens angekommen sind und, wo das Unternehmen das eine ist, das Modellschritte erlaubt, die in keinem Ordner eines Unternehmens; die Engine fügt den Ausschluss der Dateien mit Entscheidung hinzu und fragt Filter und Geltungsbereich für jede noch einmal.

## Bündel

Dateien, die zusammen ankommen, sind ein Fall, nicht mehrere: Ein PDF und eine getrennte XML-Datei derselben Rechnung sind ein Beleg. Ein Bündel hat keinen eigenen Datensatz. Es ist der Unterordner mit den Dateien darin, und der **Anführer** ist die erste Datei des Ordners nach dem Zeitpunkt, zu dem sie angelegt wurde, und dann nach ihrem Namen; von zwei Dateien mit genau demselben Zeitpunkt führt also die mit dem niedrigeren Namen. Hook, Auftrag und Durchlauf ordnen den Ordner so, daher hat ein Bündel einen Anführer und bekommt eine Entscheidung. Nur der Anführer ist ein Fall; die Auswertung liest die anderen Dateien als seine Mitglieder und hält sie in der Entscheidung fest, sodass eine Entscheidung das Bündel abdeckt.

Wie Dateien in einen Ordner kommen:

- **Hochladen von der Liste der Eingangsrechnungen:** Die Aktion Belege hochladen sendet alle Dateien eines Hochladens in einer Anfrage, und der Server legt sie in einer Transaktion in einem neuen Unterordner des Ordners des Unternehmens ab, `Upload <Datum> <Uhrzeit> <Kennung>`, sodass die Auswertung, die auf das Commit folgt, das ganze Bündel sieht.
- **Ein Unterordner, den eine Person anlegt:** Dateien, die nacheinander in einen Unterordner gelegt werden, sind ein Bündel; der Anführer ist die erste davon. Ein solches Bündel wird nicht ausgewertet, während seine Dateien ankommen: Der Hook plant nichts dafür ein, und es wird erst ausgewertet, wenn 3 Minuten lang keine Datei in den Ordner gekommen ist (`SETTLE_SECONDS`), und zwar vom nächsten Durchlauf. Eine Datei, die nach der Auswertung des Anführers ankommt, gehört zu einem Bündel, das schon eine Entscheidung hat, und wird nicht von selbst noch einmal ausgewertet.
- **Später die Anhänge einer E-Mail** ([unten](#der-e-mail-weg)).

### Was jede Datei eines Bündels ist

Die Entscheidung hält zu jeder Datei des Bündels ihr File, ihren Namen, den SHA-256 ihres Inhalts, ihre Rolle und, wo es einen gibt, den Grund fest (`bundle_files`). Die Rolle bestimmt der Leser für E-Rechnungen (`einvoice.read`):

- `data`: eine XML-Datei, die eine E-Rechnung nach EN 16931 ist (CII oder UBL);
- `embedded_data`: ein PDF, das eine solche XML trägt;
- `unreadable_data`: eine XML-Datei oder ein PDF, das eine trägt, die nicht gelesen werden kann; der Grund ist der des Lesers (`not_xml`, `doctype`, `not_an_einvoice`, `too_large` oder `no_content` für eine Datei, die nicht gelesen wurde);
- `document`: ein PDF ohne XML oder ein Bild;
- `other`: alles andere.

Eine XML-Datei, die nicht gelesen werden kann, lässt das Bündel nie stillschweigend durch: Das Bündel wird mit dem Code `xml_unreadable` gehalten, das ist der Fakt `bundle_hold`. Ein Bündel mit mehr als 50 Dateien wird bis 50 gelesen und mit `bundle_too_large` gehalten. Ein PDF mit seiner getrennten XML nach Nummer und Summen zu paaren und was zu tun ist, wenn sie abweichen, gehört zu den Teilen, die lesen und entscheiden; die Rollen sind ihr Ausgangspunkt.

### Fakten

| Fakt | Bedeutung |
|---|---|
| `intake_file_name` | Der Dateiname des Anführers. |
| `bundle_size` | Wie viele Dateien das Bündel hat. |
| `bundle_data_files` | Wie viele davon eine E-Rechnung tragen. |
| `bundle_files` | Die Dateien des Bündels als JSON, je mit File, Name, Rolle, Hash und Grund. |
| `bundle_hold` | Warum das Bündel gehalten wird: `xml_unreadable` oder `bundle_too_large`; sonst leer. |

### Von Hand ablegen

Legen Sie für jedes Bündel von Belegen einen eigenen Unterordner an (das PDF und die XML einer Rechnung oder die Anhänge, die zusammengehören) und legen Sie seine Dateien hinein. Das Bündel wird ausgewertet, sobald der Ordner 3 Minuten ruhig war, und der Durchlauf, der es aufnimmt, läuft alle 15 Minuten, sodass es zwischen 3 und 18 Minuten nach der letzten angekommenen Datei ausgewertet wird (im Mittel etwa 10 Minuten). Kommt eine Datei in den Ordner, beginnt das Warten von vorn, solange das Bündel noch keine Entscheidung hat. Eine einzelne Datei, die direkt in den Eingangsordner oder in den Ordner eines Unternehmens gelegt wird, und ein Hochladen von der Liste der Eingangsrechnungen werden sofort ausgewertet und warten nicht.

## Was mit einer Datei geschieht

1. Die Datei wird in den Eingangsordner eingefügt, durch ein Hochladen, durch den Dateimanager oder durch einen Patch. Lässt sich ihr Unternehmen nicht bestimmen, wird sie mit einem Kommentar nach To Clarify verschoben, und mehr geschieht nicht.
2. Sonst plant der Hook die Auswertung für nach dem Commit ein, für das Unternehmen und den Tag, die wie oben berechnet sind, außer für ein Bündel, das eine Person angelegt hat und das sich erst setzen muss; der Durchlauf plant alle 15 Minuten die Dateien ein, die der Hook verpasst hat, und die Bündel, die sich gesetzt haben.
3. Der Auftrag liest die Dateien des Bündels, gibt der Engine die obigen Fakten und wertet die Regeln des Unternehmens auf dem Auslöser `documents.file_received` aus.
4. Ist für den Auslöser keine Regel freigegeben, ist das Ergebnis die Entscheidung `none` mit dem Grund `no_rule_matches`: eine saubere Entscheidung, kein Fehler. Sie wird einmal für die Datei festgehalten, und weder der Durchlauf noch ein zweiter Blick auf offene Entscheidungen hält eine weitere fest, solange sich nichts ändert.

Startregeln, Vorlagen und Aktionen der Kette kommen mit den Teilen hinzu, die sie bauen; eine Regel auf diesem Auslöser wird wie jede andere geschrieben und freigegeben ([Regelmodell](rules.md)).

## Hochladen von der Liste der Eingangsrechnungen

Die Liste der Eingangsrechnungen hat die Aktion **Belege hochladen**. Ihr Dialog fragt nach dem Unternehmen (das Standardunternehmen des Benutzers ist voreingestellt) und nimmt mehrere Dateien, gewählt oder hineingezogen. Ein Hochladen nimmt höchstens 50 Dateien der Typen PDF, XML, PNG, JPEG und WEBP, jede höchstens 25 MB; eine Datei, die nicht angenommen wird, weist das ganze Hochladen ab, bevor etwas geschrieben wird. Die Methode `automatisierungsbote.documents_upload.upload_documents` braucht das Recht, Eingangsrechnungen anzulegen und das Unternehmen zu lesen, und legt die Dateien als private Files im neuen Bündelordner ab.

## Der E-Mail-Weg

Ein E-Mail-Konto für Belege ist noch nicht benannt oder freigegeben, und die App liest keine E-Mails. Die Nahtstelle, die sie lässt, ist das Bündel: Die Anhänge einer E-Mail sind ein Bündel, also legt, was sie einsammelt, sie in einer Transaktion in einem Unterordner des Ordners des Unternehmens ab, genau wie das Hochladen (`documents_upload.upload_documents` zeigt, wie), und der Rest der Kette braucht keine Änderung. Der Anführer eines solchen Bündels ist sein erster Anhang.

## Lesungen und Konsens

Ein Beleg wird zweimal gelesen, aus der Textebene und aus den Seitenbildern, und die beiden Lesungen werden zu einem Datensatz gesichert. Das Paket stellt die Frage einmal: `structure(load)` in `structure_templates.py` ist die Vorlage `documents.structure` (Version 1) mit einer Textlesung und einer Lesung der Seitenbilder, `core_fields` aus der Strukturdefinition und der Antwort von `schema.record()`. Die Maschine fragt jede Lesung beim Modell der Firma und, wo die Firma ein zweites nennt, auch beim zweiten ([Modellschritte](model-steps.md#lesungen-und-ein-zweites-modell)). Eine Datei ohne Textebene hat keine Textlesung, die Vorlage wird dann nicht gefragt, und die Datei bleibt bei einer Person. Die beiden Vorlagen mit einer Lesung, `documents.structure_text` und `documents.structure_pages`, bleiben als die Teile, aus denen die Lesungen gemacht sind; das Paket erklärt `documents.structure`.

### Was die Maschine tut und was der Konsens tut

Die Maschine sichert die Antworten einer Vorlage Feld für Feld: Schweigen widerspricht keinem Wert, Listen werden Eintrag für Eintrag verglichen, und die gesicherte Antwort nimmt den ersten Wert, den eine Lesung gibt. Sie vergleicht genau das, was sie bekommt. Deshalb nennt die Vorlage der Maschine nur die Felder, deren Text die Anweisung festlegt (`consensus.ENGINE_FIELDS`: die Belegart, das Ausstellungsdatum, die Währung und die Art des Adressaten); eine Lesung, die dort abweicht, ist `readings_disagree`, bevor etwas anderes geprüft wird.

Der Rest ist `consensus.py`, ein Modul ohne Frappe, das die eigene Funktion der Maschine, `readings.settle`, aufruft, damit der Vergleich nicht zweimal geschrieben steht. Es fügt hinzu, was eine Buchung braucht und eine einzelne Frage nicht kennt. Zuerst bringt es jede Lesung in eine kanonische Form: Beträge auf den Cent ohne Vorzeichen, Sätze ohne nachgestellte Nullen, Kennungen und IBANs ohne Leerzeichen und Satzzeichen, Einheiten auf ihre Gruppe (`H87`, `EA` und `Stk` sind eine), Namen ohne Groß- und Kleinschreibung, Akzente und Satzzeichen, die Zeilen der Steueraufteilung in der Reihenfolge ihrer Sätze. Die Namen einer Partei, die einander enthalten (oder zu mindestens 92 % gleich sind), werden zu einem Namen gemacht. Dann vergleicht `settle` die kanonischen Lesungen in `CORE_FIELDS`: Art, Nummer, Datum, Währung, die Nummer der Bezugsrechnung, Verkäufer und Käufer (Name, USt-IdNr., Steuernummer), die Art des Adressaten, das belastete Konto und das Mandat, die vier Summen und die Steueraufteilung. Eine Straße, ein Verweis, eine Bemerkung oder ein Befreiungstext macht einen Beleg nie ungesichert.

`settle_document(readings, reference, einvoice=None, bundle_hold=None)` nimmt die gültigen Antworten der Lesungen, wie die Maschine sie festhält (`Given(label, facts)` mit den Bezeichnungen `text`, `pages` und `text#2`, `pages#2` für ein zweites Modell; `given_of` macht eine aus einer Struktur und `structure_of` macht aus Fakten wieder eine), den Tag, an dem der Beleg beurteilt wird, die Struktur der E-Rechnung, wo das Bündel eine hat, und das `bundle_hold` des Eingangs. Das Ergebnis ist ein `Consensus` in einem von vier Zuständen.

| Zustand | Bedeutung |
|---|---|
| `settled` | Kern und Zeilen sind gesichert. `structure` ist der Datensatz des Belegs. |
| `settled_without_lines` | Kern, Summen und Steueraufteilung sind gesichert, die Zeilen nicht ([unten](#gesichert-ohne-zeilen)). |
| `held` | Der Beleg wird aus einem Grund gehalten, der keine Frage der Übereinstimmung ist. |
| `not_settled` | Die Lesungen sichern den Beleg nicht. |

### Die Regeln

- **Eine Lesung, die ihre Prüfungen nicht besteht, ist nicht verwendbar** (`reading_checks`: die Beträge sind Zahlen, die Zeilen summieren sich, Basis mal Satz ist die Steuer, Netto plus Steuer ist Brutto, IBANs und USt-IdNr. sind wohlgeformt, die Daten sind plausibel, die weiteren Belege sind gezählt). Eine Lesung, die nur die Prüfungen ihrer Zeilen nicht besteht, wird ohne sie verwendet, und die Beobachtung `reading_lines_dropped` sagt das.
- **Regel A.** Mindestens eine verwendbare Textlesung und eine verwendbare Lesung der Seitenbilder, von denen keine einer anderen in einem Kernfeld widerspricht. Sonst `no_reading`, `readings_unusable` (mit den Codes der gescheiterten Prüfungen je Lesung), `reading_kind_missing` (welche Art) oder `readings_disagree` (welche Lesungen in welchem Feld abweichen, wie die Maschine es formuliert). Mit einem zweiten Modell müssen alle vier Lesungen übereinstimmen.
- **Bestätigte Werte.** Ein Geld- oder Identitätswert (Nummer, Datum, USt-IdNr. oder sonst Steuernummer des Verkäufers, die vier Summen, das belastete Konto, die Art des Adressaten, die Steueraufteilung), den nur eine Art von Lesung gibt, ist nicht bestätigt: `core_field_weak` mit dem Feld. Ein anderer Kernwert braucht zwei Lesungen. Ein Wert, ohne den eine Buchung nicht auskommt (Nummer, Datum, Netto- und Bruttosumme, Name des Verkäufers), den keine Lesung gibt, ist `core_field_missing`. Ein Wert, den keine Lesung gibt und den eine Buchung nicht braucht, ist stumm. Der gesicherte Beleg muss selbst seine Prüfungen bestehen, sonst ist er `settled_checks_failed`.
- **Die E-Rechnung sind die Daten, wo es eine gibt**, allein oder in ein PDF eingebettet. Ihre eigenen Prüfungen müssen bestehen, sonst wird das Bündel mit `xml_unreadable` und den Codes der gescheiterten Prüfungen gehalten; ein XML wird nie als nicht vorhanden behandelt. Lesungen sind dann nicht nötig. Was die Seite anders sagt, ist eine Beobachtung (`page_differs_from_xml`, das Feld und die Lesung), kein Fehler, mit einer Ausnahme: Stimmen die Seitenlesungen untereinander überein (eine Text- und eine Bildlesung, keine widerspricht) und widersprechen sie der E-Rechnung in der Nummer, im Datum oder in einer der Summen, wird der Beleg mit `xml_differs_from_page` und den Feldern gehalten.
- **Die Zahlungsart.** Ein gedruckter Lastschrift-Satz gewinnt über den Code der E-Rechnung und über eine Lesung ohne ihn. Eine Lesung gilt als Drucker des Satzes, wenn sie `direct_debit` sagt und den Satz, das belastete Konto oder das Mandat druckt. Das Ergebnis ist `direct_debit`, und der Datensatz nennt die Übersteuerung (`overrides`, `payment_means_from_statement`).
- **Konten.** Ein Konto, das nur eine Art von Lesung druckt, wird mit der Beobachtung `account_unconfirmed` verworfen; es blockiert nie.
- **Mehrere Belege in einer Datei** halten den Beleg mit `several_documents_in_file`; die Zahl ist die größte, die eine Lesung angibt, und die Lesung, die die meisten aufführt, gibt ihre Art, Seiten, Nummer und Summe. Auch nicht verwendbare Lesungen zählen. Ein **Halten des Bündels** durch den Eingang (`xml_unreadable`, `bundle_too_large`) ist der Grund, vor jedem anderen.

### Darstellungsunterschiede

Dieselbe Tatsache anders geschrieben ist kein Widerspruch. Werte werden in der kanonischen Form von oben verglichen. Zeilen werden nur nach Menge, Einzelpreis, Nettobetrag und Steuersatz verglichen; Menge und Preis, deren Produkt der Nettobetrag ist, treten hinter den Nettobetrag zurück, sodass ein Preis je hundert und ein Preis je Stück eine Tatsache sind; Einheit, Position, Namen und Beschreibungen werden nicht verglichen. Eine Zeile, die eine Lesung druckt und eine andere als Zuschlag im Summenblock druckt (der Nettobetrag ist gleich `totals.charges` und bringt die Lesungen auf dieselbe Zeilenzahl), wird aus der Lesung genommen, die sie als Zeile druckt, und die Beobachtung `charge_printed_in_totals` sagt das; passt der Zuschlag auf mehr als eine Zeile, wird nichts geraten. Dieselbe Paarung gilt zwischen der Seite und einer E-Rechnung.

### Gesichert ohne Zeilen

Ein Beleg bleibt nicht allein wegen seiner Zeilen hängen. Sind Kern, Summen und Steueraufteilung gesichert und die Zeilen nicht (`lines_missing`: keine Lesung hat Zeilen; `lines_not_confirmed`: nur eine Art hat sie; `lines_disagree`: die Lesungen widersprechen sich in einer Zeile; `lines_checks_failed`: die gesicherten Zeilen ergeben nicht die Summen), ist der Zustand `settled_without_lines`: Der Datensatz hat keine Zeilen, `reason` ist der Grund der Zeilen, und `rate_lines` hält je Zeile der Steueraufteilung eine `RateLine(category, rate, net, tax)` (für einen Beleg ohne Steuer mit gleicher Netto- und Bruttosumme eine Zeile zum Satz 0). Ein späterer Entwurf kann eine Zeile je Steuersatz buchen und sie als aus den Summen gemacht kennzeichnen. Wo auch das nicht geht, ist der Beleg `not_settled` mit `no_rate_lines`.

## Der Datensatz

`record.py` macht den gesicherten Beleg und sein Zustandekommen zu einem JSON-Anhang des Falls. `build(consensus, bundle_files)` macht den Datensatz als einfache Werte, `dump` schreibt ihn als kanonisches JSON (sortierte Schlüssel, keine Leerzeichen), `load` liest einen zurück und weist einen Text ab, der kein Datensatz dieses Aufbaus ist, und `write(consensus, store, bundle_files)` gibt den Namen `document-record.json` und die Bytes an das `store(name, content)` des Aufrufers, der sie als privates File anhängt. Ein Datensatz hält:

- `format` (den Aufbau, 1), `state`, `settled`, `lines_settled` und `reason` (`code`, `detail`);
- `document`: die gesicherte Struktur von `schema.py` oder nichts;
- `data_source` (`einvoice` oder `readings`), `einvoice_fields` (die Felder, die aus der E-Rechnung kamen) und `overrides` (die Felder, die von anderswo kamen, etwa `payment.means`);
- `readings`: je Lesung ihre Bezeichnung, ob sie verwendbar war, die Codes der Kernprüfungen, die sie nicht bestand, und ob ihre Zeilen weggelassen wurden, nie ihre Werte;
- `observations`, `rate_lines`, `further_documents` und `further` sowie `bundle_files`, wie der Eingang sie festgehalten hat.

Kein Grund und keine Beobachtung trägt einen Wert des Belegs, nur Codes, Felder und Bezeichnungen von Lesungen.

## Fakten eines Konsens

`facts.py` erklärt die skalaren Fakten eines Konsens für Bedingungen (`FACTS`) und gibt ihre Werte (`facts(consensus)`). Ein Wert, den der Beleg nicht gibt, ist leer, und so ist jeder Wert eines Belegs, der nicht gesichert ist.

| Fakt | Bedeutung |
|---|---|
| `reading_settled`, `lines_settled` | Ob der Beleg gesichert ist und ob seine Zeilen es sind. |
| `reading_state`, `reading_reason` | Der Zustand und der Grund-Code. |
| `document_type`, `document_number`, `document_date`, `document_currency` | Art, Nummer, Ausstellungsdatum und Währung. |
| `total_net`, `total_vat`, `total_gross` | Die Summen. |
| `seller_name`, `seller_vat_id`, `seller_tax_number` | Die Identität des Verkäufers. |
| `addressee_kind`, `payment_means` | An wen der Beleg gerichtet ist und wie er bezahlt wird. |
| `further_documents` | Wie viele weitere Belege die Datei hält. |
| `einvoice_present` | Ob die Daten eine E-Rechnung sind. |
| `observation_count` | Wie viele Beobachtungen der Konsens festgehalten hat. |

Das Paket registriert keine Faktenquelle für diese Fakten. Ein Konsens wird aus den Lesungen gemacht, die eine Entscheidung festgehalten hat, und keine Faktenquelle sieht sie vor der Auswertung; eine Aktion, die die Lesungen sichert und den Datensatz schreibt, ruft deshalb `facts` auf und fügt das Ergebnis den Fakten des Falls hinzu.
