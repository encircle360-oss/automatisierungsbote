<!-- translated from docs/en/architecture.md sha256 358c913679448ed752060f7979fb8d7ce47fde11869502c66de3534e3aeebe18 -->
# Architektur

[English](../en/architecture.md)

Diese Seite beschreibt, wie die App geteilt ist. Sie beschreibt die Teile, die es gibt; alles andere ist eine Richtung, kein Versprechen.

## Kern und Pakete

Die App hat zwei Schichten:

- **Der Kern** (`automatisierungsbote/core/`) kennt keine Fachlichkeit und importiert kein Frappe, so dass seine Tests ohne Bench laufen. Er soll alles enthalten, was nicht davon abhängt, was automatisiert wird: Regeln und ihre Bedingungen, Prüfungen, Entscheidungen, die Prüfliste, die Modi einer Regel, das Rückgängigmachen und die Nachvollziehbarkeit.
- **Die Pakete** (`automatisierungsbote/packs/`) bringen eine Fachlichkeit. Ein Paket trägt ein, womit der Kern arbeitet: Faktenquellen, die sagen, was über einen Fall bekannt ist; Aktionen, die etwas in ERPNext tun; und Prüfungen, die bestehen müssen, bevor eine Aktion laufen darf. Das erste Paket ist die Buchhaltung (`automatisierungsbote/packs/accounting/`).

Der Kern kennt kein Paket. Ein Test hält beide Schichten an ihre Importe: Der Kern importiert weder Frappe noch ein Paket, und kein Paket importiert Frappe auf oberster Ebene.

## Das Register

Das Register (`automatisierungsbote/core/registry.py`) ist der einzige Teil des Kerns, den es heute gibt.

- Ein Paket ist ein Modul mit einer Funktion `register(registry)`. `automatisierungsbote/packs/__init__.py` listet die Pakete der App, und `registry.build(packs)` lässt jedes von ihnen eintragen.
- Ein Eintrag hat eine Art (Faktenquelle, Aktion oder Prüfung), einen Namen, den Namen seines Pakets und ein aufrufbares Ziel.
- Ein Name ist schlicht: Wörter in Kleinbuchstaben, verbunden mit `_`, in Gruppen verbunden mit `.`, etwa `bank.fees`. Innerhalb einer Art ist ein Name eindeutig; ihn ein zweites Mal einzutragen ist ein Fehler, gleich welches Paket es versucht.
- Die Auflistung ist nach Art und dann nach Name sortiert und hängt so nicht von der Reihenfolge ab, in der die Pakete eintragen.

Das Paket Buchhaltung trägt noch nichts ein. Es enthält die Entscheidungen über Bankdaten als reine Funktionen über einfache Datensätze, ohne Frappe, beschrieben in [Paket Buchhaltung](accounting.md).

## Die Seite von Frappe

Die Teile, die Frappe brauchen, liegen außerhalb des Kerns: `hooks.py`, das Modul mit Arbeitsbereich und Seitenleiste, der Eintrag in der Leiste (`dock/`), der Kasten „Über Automatisierungsbote“ (`about.py` ohne Frappe, `about_block.py` für den Desk, `fixtures/`), die Übersetzungen (`translations/de.csv`) und das Aufräumen, wenn die App entfernt wird (`install.py`).
