<!-- translated from docs/en/rules.md sha256 1001a7a601eead5862ab446f3a5b89fce718b5f8aee626e199071ad23b161c6c -->
# Regelmodell

[English](../en/rules.md)

Diese Seite beschreibt, wie der Kern eine Regel abbildet, auswertet und das Ergebnis festhält. All das ist reines Python in `automatisierungsbote/core/` und durch die Tests ohne Bench abgedeckt. Wie eine Site Regeln und Entscheidungen speichert, beschreibt [Datenmodell](data-model.md), und wie die Engine damit Dokumente auswertet, [Engine](engine.md).

## Fakten

Ein Fakt ist, was über einen Fall bekannt ist, etwa der Betrag oder die IBAN der Gegenseite einer Banktransaktion. Eine Faktenquelle eines Pakets erklärt ihre Fakten mit Schlüssel, Typ und Bezeichnung und liefert sie nach Schlüssel. Der Typ stammt aus einer festen Menge:

| Typ | Wert | Verglichen |
|---|---|---|
| Text (`text`) | eine Zeichenkette | ohne Rücksicht auf Groß- und Kleinschreibung, jede Folge von Leerraum als ein Leerzeichen |
| Code (`code`) | eine Zeichenkette, etwa eine IBAN oder eine Referenz | ohne Rücksicht auf Groß- und Kleinschreibung und ohne jeden Leerraum |
| Zahl (`number`) | ein `Decimal` oder ein `int` | nach ihrem exakten Wert; ein Float ist nie eine Zahl |
| Datum (`date`) | ein `datetime.date`, kein Datetime | nach dem Tag |
| Wahrheitswert (`boolean`) | `True` oder `False` | wie er ist |

Eine Faktenquelle lässt einen Fakt weg, für den sie nicht einstehen kann: Ein Feld, das die Quelle vielleicht nicht füllt, wird weggelassen, wenn es leer ist. `None` liefert sie nur, wenn sie weiß, dass der Wert leer ist.

## Bedingungen

Die Bedingungen einer Regel sind Gruppen von Zeilen. Die Zeilen einer Gruppe sind mit UND verbunden, die Gruppen mit ODER. Eine Zeile prüft einen Fakt mit einem Operator und einem Wert:

| Operator | Wert | Typen |
|---|---|---|
| `equals` | ein Wert | alle |
| `in` | eine Liste von Werten | Text, Code, Zahl, Datum |
| `starts_with`, `ends_with`, `contains` | eine Zeichenkette | Text, Code |
| `regex` | ein Muster der sicheren Teilmenge | Text, Code |
| `between` | der kleinste und der größte Wert, beide eingeschlossen | Zahl, Datum |
| `greater_than`, `less_than` | ein Wert, echt größer oder kleiner | Zahl, Datum |
| `is_set`, `is_not_set` | keiner | alle |

Bedingungen werden gegen die Typen der Fakten übersetzt, die die Faktenquellen für den Auslöser der Regel erklären. Ein Fakt, den der Auslöser nicht erklärt, ein Operator, der nicht zum Typ passt, oder ein Wert, der nicht zum Operator passt, ist ein Fehler bei der Freigabe der Regel, nie bei der Auswertung eines Falls. Die Auswertung übersetzter Bedingungen wirft nie einen Fehler, gleich was die Fakten eines Falls enthalten.

## Muster

Eine Zeile mit `regex` nutzt eine sichere Teilmenge regulärer Ausdrücke (`core/pattern.py`), die in einer Zeit linear zur Länge des Textes prüft, so dass kein Muster die Auswertung anhalten kann:

- einzelne Zeichen, `.`, `\d \D \w \W \s \S` und Klassen wie `[a-z0-9_]` oder `[^0-9]`;
- `*`, `+`, `?`, `{n}`, `{n,}` und `{n,m}` nach einem Zeichen, `.` oder einer Klasse, mit n und m höchstens 50;
- `^` am Anfang und `$` am Ende einer Alternative und `|` zwischen Alternativen.

Gruppen, Rückverweise, Vorausschau und Rückschau, genügsame oder besitzergreifende Quantoren und Schalter werden beim Übersetzen der Regel zurückgewiesen. Ein Muster hat höchstens 200 Zeichen und höchstens 400 Schritte, wenn seine Wiederholungen ausgeschrieben sind. Ein Muster sucht überall im Text, wenn es nicht verankert ist, und achtet nicht auf Groß- und Kleinschreibung. Ein Text mit mehr als 10.000 Zeichen wird nicht durchsucht; die Zeile ist dann unbekannt.

## Drei Werte

Eine Zeile ist wahr, falsch oder unbekannt:

- Eine Zeile ist **unbekannt**, wenn ihr Fakt in den Fakten des Falls fehlt, wenn der Wert nicht den Typ des Fakts hat, wenn ein Text- oder Code-Fakt eine leere Zeichenkette ist oder wenn ein Text zu lang ist, um von einem Muster durchsucht zu werden. Unbekannt wird nie als „nicht gesetzt“ gelesen: `is_not_set` auf einem fehlenden Fakt ist unbekannt, nicht wahr.
- Eine Zeile ist nur dann **nicht gesetzt**, wenn die Faktenquelle `None` geliefert hat: Dann ist `is_set` falsch, `is_not_set` wahr und jeder andere Operator falsch.
- Sonst entscheidet der Operator zwischen wahr und falsch.

Gruppen und Bedingungen verbinden die Zeilen:

- Eine Gruppe ist falsch, wenn eine ihrer Zeilen falsch ist, sonst unbekannt, wenn eine unbekannt ist, sonst wahr.
- Die Bedingungen sind wahr, wenn eine Gruppe wahr ist, sonst unbekannt, wenn eine Gruppe unbekannt ist, sonst falsch.

Ein fehlender Fakt macht eine positive Bedingung daher nie wahr. Mehr zu wissen dreht ein wahres oder falsches Ergebnis nie in sein Gegenteil; es kann nur ein unbekanntes Ergebnis wahr oder falsch machen.

## Regelversionen

Eine Regel hat einen festen Schlüssel wie `bank.fees`, den sie über Änderungen hinweg behält, und eine Version ab 1. Ihr Inhalt ist, was sie tut: der Auslöser, die Bedingungen, die Aktion und ihre Parameter, die Prüfungen, die sie zu denen der Aktion hinzufügt, und der Modellschritt, wenn sie einen hat. Ein Modellschritt nennt eine Prompt-Vorlage, deren Version und den Namen, den seine Antwort annimmt.

- Der Inhalt hat eine kanonische JSON-Form: Schlüssel sortiert, kein Leerraum, ein `Decimal` als sein exakter Wert ohne nachgestellte Nullen, Daten gekennzeichnet, Floats zurückgewiesen. Die Reihenfolge der Zeilen und Gruppen bleibt erhalten, weil sie das ist, was der Mensch geschrieben hat; die Reihenfolge der hinzugefügten Prüfungen nicht, weil sie alle bestehen müssen.
- Der **Hash** einer Regel ist der SHA-256 dieser Form. Er ist für denselben Inhalt derselbe, gleich in welcher Reihenfolge die Schlüssel der Parameter stehen.
- Eine Änderung des Inhalts ist eine **neue Version**: Eine Änderung behält den Schlüssel und bekommt die nächste Version. Eine Änderung des Zustands oder des Modus ist keine neue Version, weil keiner von beiden zum Inhalt gehört.
- Jedes Problem von Bedingungen und einer Regel gegen das Register trägt neben seiner englischen Meldung einen einfachen Code und das, worum es geht, so dass die Benutzeroberfläche es in der Sprache des Benutzers formuliert.
- Vor der Freigabe wird eine Regel gegen das Register geprüft: Ihr Auslöser, ihre Aktion, ihre Prüfungen und ihre Prompt-Vorlage müssen erklärt sein, jede Prüfung muss für die Aktion gelten, die Vorlage muss die Version haben, die die Regel nennt, darf nur Fakten senden, die der Auslöser erklärt, und muss eine Antwort festlegen, eine Auswahl aus einem Parameter muss den Parameter als Liste von Werten finden, die Antwort darf keinen Namen eines Fakts erhalten, den der Auslöser erklärt, und die Bedingungen müssen sich übersetzen lassen, wobei sie die Fakten prüfen dürfen, die die Antwort hinzufügt ([Modellschritte](model-steps.md)).

## Zustände und Modi

Eine Regelversion hat einen Zustand und einen Modus. Der Zustand sagt, ob sie überhaupt teilnimmt; der Modus sagt, wie weit sie gehen darf. Die Rollen sind hier Namen und werden anderswo gegen die Person geprüft: `Automatisierungsbote Manager` ist der Verwalter, und `Automatisierungsbote` ist der handelnde Benutzer der Engine.

| Wechsel | Von | Nach | Wer | Grund |
|---|---|---|---|---|
| freigeben (`release`) | Entwurf | freigegeben | Verwalter | nicht nötig |
| verwerfen (`discard`) | Entwurf | stillgelegt | Verwalter | nicht nötig |
| aussetzen (`suspend`) | freigegeben | ausgesetzt | Verwalter oder Engine | nötig |
| fortsetzen (`resume`) | ausgesetzt | freigegeben | Verwalter | nötig |
| stilllegen (`retire`) | freigegeben oder ausgesetzt | stillgelegt | Verwalter | nötig |

Eine stillgelegte Version kommt nie zurück. Die Engine darf nur aussetzen, nach einem Rückgängigmachen, das die Regel als falsch benennt.

Die Modi, vom geringsten zum stärksten, sind aus, Schatten, Vorschlag und automatisch. Der Verwalter darf den Modus einer Version im Entwurf, freigegeben oder ausgesetzt ändern, immer mit Grund, von jedem Modus in jeden anderen mit einer Ausnahme: Automatisch erreicht eine Version nur aus dem Schattenmodus, nur wenn die Trefferquoten-Schwelle für sie bestanden ist, und nie als Entwurf.

## Ergebnisse

Für einen Fall wertet die Engine jede Regel des Auslösers aus und gibt die Ergebnisse an `derive_outcome`, zusammen mit dem Hauptschalter des Unternehmens, der sagt, ob automatisches Ausführen überhaupt erlaubt ist. Nur freigegebene Regeln, die nicht aus sind, nehmen teil.

- **sicher** (`certain`): Genau eine Regel trifft auf bekannten Fakten zu, jede Prüfung ist bestanden, und ihr Modellschritt, wenn sie einen hat, hat eine gültige Antwort gegeben.
- **Vorschlag** (`proposal`): Eine Regel trifft zu, aber eine Prüfung ist nicht bestanden, ein Fakt, den sie liest, ist unbekannt, ihr Modellschritt hat keine gültige Antwort gegeben, oder mehrere Regeln treffen zu; oder ihr Modus oder der Hauptschalter begrenzt sie.
- **Kandidat** (`candidate`): Keine Regel trifft auf bekannten Fakten zu, aber mindestens eine könnte: Ihre Bedingungen sind unbekannt.
- **keine** (`none`): Keine Regel trifft zu.

Eine Regel mit Modellschritt tritt hinter jede zutreffende Regel ohne Modellschritt zurück: Sie nimmt dann nicht teil, und der Grund `model_step_yields` nennt sie.

Der wirksame Modus ist der Modus der zutreffenden Regel. Der Hauptschalter begrenzt automatisch auf Vorschlag, und ein Fall, der nicht sicher ist, wird auf Vorschlag begrenzt. Nur ein sicherer Fall im wirksamen Modus automatisch wird ausgeführt. Im Schattenmodus wird nichts ausgeführt oder als Vorschlag gezeigt, und die Klasse ist die, die die Regel aus sich heraus erreicht, ohne die Begrenzung durch den Hauptschalter, so dass Schattenentscheidungen messen, was automatisches Ausführen täte. Jedes Urteil nennt seine Gründe mit Code.

## Entscheidungsdatensatz

Eine Entscheidung ist der unveränderliche Wert einer Auswertung eines Falls. Sie enthält den Gegenstand (Dokumenttyp und Name), die Generation der Auswertung, das Ergebnis, den wirksamen Modus und ob ausgeführt wird, die Regeln, auf denen sie beruht, mit Schlüssel, Version und Hash, die verwendeten Fakten, die Prüfergebnisse mit ihren Gründen, die Vorschau der Aktion und für einen Modellschritt den Aufruf, wie er geschah: Vorlage und Version, Modell, gesendete Fakten, Rohantwort, ob die Antwort gültig war, die Dauer, die Art der Frage mit ihren erlaubten Antworten und die Fakten, die eine gültige Antwort hinzugefügt hat.

- Ihr kanonisches JSON wird gespeichert, und ihr SHA-256 kennzeichnet sie.
- Ihr Duplikatschlüssel `<Dokumenttyp>:<Name>:<Generation>` erlaubt eine Entscheidung je Gegenstand und Generation.
- Fakten, Vorschauen, die Einzelheiten der Gründe und der Modellaufruf können Personen und Konten nennen. Sie werden mit der Entscheidung gespeichert und nie protokolliert: `log_fields()` liefert nur Kennungen und Klassen, und die Darstellung einer Entscheidung zeigt dasselbe.

## Trefferquoten-Schwelle

Die Schwelle entscheidet, ob eine Regelversion vom Schatten- in den automatischen Modus wechseln darf. Sie liest einfache Datensätze von Schattenentscheidungen: den Gegenstand, zu dem sie gehören (Schlüssel und Hash der Regel und für einen Modellschritt die Vorlage, deren Version und das Modell), die Zeit der Entscheidung, ob die Prüfungen bestanden sind und ob das, was die Regel getan hätte, mit dem übereinstimmt, was ein Mensch am Ende getan hat. Sie zählt nur Datensätze genau dieses Gegenstands, deren Prüfungen bestanden sind und die ein Mensch bearbeitet hat; eine Änderung der Regel, der Vorlage oder des Modells ist ein anderer Gegenstand und beginnt bei null. Zwei Regeln mit demselben Inhalt, etwa dieselbe Regel unter zwei Schlüsseln oder in zwei Unternehmen, teilen den Hash, nicht aber den Schlüssel, so dass jede ihre eigenen Belege braucht.

| Parameter | Deterministische Regel | Regel mit Modellschritt |
|---|---|---|
| Entscheidungen mindestens | 15 | 50 |
| Spanne von der ersten bis zur letzten Entscheidung mindestens | 1 Kalendermonat | 1 Kalendermonat |
| Übereinstimmung mindestens | 100 % | 98 % |
| keine Abweichung unter den letzten | – | 50 |

Die Parameter können als Argumente übergeben werden. Das Urteil nennt für jede nicht erfüllte Bedingung einen Grund, mit den Zahlen, auf denen es beruht.
