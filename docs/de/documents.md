<!-- translated from docs/en/documents.md sha256 c83dd099a810560d5b684d509523548151fa42f2e8e49de94a5f377adf137f2d -->
# Paket Belege

[English](../en/documents.md)

Das Paket Belege (`automatisierungsbote/packs/documents/`) ist die Kette von einer Datei, die im Eingangsordner ankommt, bis zur Eingangsrechnung. Diese Seite beschreibt den ersten Teil davon, den Eingang: die Ordner, wie eine Datei zum Fall wird, zu welchem Unternehmen und welchem Tag sie gehört, wie Dateien, die zusammen ankommen, ein Fall sind, und was heute mit einer Datei geschieht. Die Teile, die einen Beleg lesen, die festen Regeln anwenden und buchen, werden dort beschrieben, wo sie gebaut sind.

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
