"""Words on buttons and fields, in more languages and in disguise. Only an ADDITION to config/security_policy.json: it can make a
decision stricter, never softer.

A list can never hold every language. So there are two rules that need no list: a button in an alphabet that KIRO's rules cannot
read always asks, and a word that mixes alphabets (a Cyrillic 'a' in 'Pay') always asks.
"""
import re
import unicodedata

PAY = ("kaufen", "jetzt kaufen", "bezahlen", "zahlen", "zahlungspflichtig", "bestellen", "bestellung", "spenden", "überweisen", "buchen", "payer", "acheter", "commander",
       "achat", "réserver", "prenota", "prenotare", "boeken", "virement", "comprar", "pagar", "pago", "compra", "pedido", "donar", "transferir", "reservar", "acquista", "paga", "ordina", "compre",
       "koop", "kopen", "betalen", "bestel", "खरीद", "ख़रीद", "भुगतान", "ऑर्डर", "पेमेंट", "दान करें", "बुक करें", "కొన", "చెల్లి", "ఆర్డర్", "పేమెంట్", "బుక్ చేయ", "কিনুন", "পেমেন্ট",
       "অর্ডার", "পরিশোধ", "বুক করুন")
ACT = ("senden", "absenden", "löschen", "entfernen", "bestätigen", "zustimmen", "akzeptieren", "annehmen", "registrieren", "abonnieren", "teilen", "veröffentlichen", "hochladen",
       "speichern", "abmelden", "envoyer", "supprimer", "confirmer", "accepter", "partager", "publier", "s'inscrire", "enviar", "eliminar", "borrar", "confirmar", "aceptar",
       "compartir", "publicar", "registrarse", "invia", "elimina", "conferma", "accetta", "verzenden", "verwijderen", "bevestigen", "accepteren")
# Only for buttons in programs. There they change the PC or your data; on a web page many of them are harmless ("Reset filters").
# Also for entries of a list, because some lists start an entry at once. Choosing 'Fax' or 'Print' in a list is harmless.
ROW_ACT = (
    # take away
    "sell all", "renew contract", "renew subscription", "admit patient", "email all", "mail all", "message all", "notify all", "refund", "withdraw", "discharge", "cancel appointment", "cancel order", "cancel booking", "cancel subscription", "cancel membership", "cancel account", "cancel plan",
    "erase", "wipe", "shred", "purge", "destroy", "discard", "drop", "trash", "bin", "recycle bin", "empty", "clear all", "clear history", "clear data", "clear everything", "truncate",
    "overwrite", "revoke", "deactivate", "terminate", "end task", "kill", "force quit", "force stop", "don't save", "do not save", "revert", "roll back", "rollback", "unlink", "unpair", "forget",
    "papierkorb", "leeren", "verwerfen", "nicht speichern", "überschreiben", "vernichten", "beenden erzwingen", "corbeille", "vider", "écraser", "effacer", "vaciar", "sobrescribir", "descartar",
    "svuota", "cancella", "sovrascrivi", "scarta", "wissen", "leegmaken", "weggooien", "apagar", "excluir", "esvaziar",
    # the PC, programs and rights
    "install", "uninstall", "deinstall", "reset", "factory", "restore defaults", "restore", "restart", "reboot", "shut down", "shutdown", "power off", "log off", "hibernate", "update now", "upgrade",
    "update and restart", "deploy", "push", "merge", "commit", "release", "execute", "run anyway", "open anyway", "trust", "grant", "permit", "authorize", "authorise", "sign document", "disable",
    "turn off", "switch off", "disconnect", "block", "ban", "unblock", "unlock", "lock", "encrypt", "decrypt", "override", "bypass", "ignore warning", "replace all",
    "installieren", "deinstallieren", "zurücksetzen", "formatieren", "neu starten", "neustart", "herunterfahren", "deaktivieren", "ausschalten", "trennen", "vertrauen", "erlauben", "zulassen",
    "installer", "désinstaller", "réinitialiser", "formater", "redémarrer", "éteindre", "désactiver", "autoriser", "instalar", "desinstalar", "restablecer", "formatear", "reiniciar", "desactivar",
    "permitir", "installa", "disinstalla", "formatta", "riavvia", "disattiva", "consenti", "installeren", "verwijder", "uitschakelen", "toestaan", "desativar")
PROGRAM_ACT = (
    *ROW_ACT,
    # to other people
    "forward", "broadcast", "notify", "call", "call now", "dial", "answer", "go live", "tweet", "comment", "message", "email", "e-mail", "mail", "fax", "print", "export to", "sync", "synchronize",
    "follow", "join", "leave", "weiterleiten", "antworten", "drucken", "anrufen", "transférer", "répondre", "imprimer", "appeler", "reenviar", "responder", "imprimir", "llamar", "inoltra", "rispondi",
    "stampa", "doorsturen", "beantwoorden", "afdrukken", "encaminhar",
    # contracts
    "cancel subscription", "cancel membership", "cancel order", "cancel booking", "complete booking", "finish booking", "place booking", "make booking", "make a booking", "finalise booking", "finalize booking", "cancel appointment", "cancel account", "cancel plan", "kündigen", "stornieren", "résilier", "annuler la commande",
    "cancelar suscripción", "make public", "public", "go public", "flash", "firmware", "burn", "discharge", "admit", "prescribe", "abgeben", "einreichen", "soumettre", "déposer", "valider", "presentar",
    "inviare", "indienen", "enrol", "enroll", "apply now", "vote", "file claim", "claim", "schedule")
PROGRAM_PAY = ("renew", "top up", "top-up", "withdraw", "bid", "bid now", "rent", "add funds", "deposit", "refund", "invest", "sell", "trade", "tip", "recharge", "lease", "hire", "redeem", "settle",
               "aufladen", "abheben", "mieten", "verlängern", "verkaufen", "überweisung", "louer", "renouveler", "vendre", "alquilar", "renovar", "vender", "noleggia", "rinnova", "vendi", "huren",
               "verkopen", "encomendar", "alugar", "valider la commande", "commande", "transferencia", "transferência", "bonifico", "overschrijving", "lastschrift", "prélèvement")
# sentences in a question window. After these, also "OK", "Start" and "Next" are asked each time.
WARNING = ("are you sure", "cannot be undone", "can't be undone", "can not be undone", "not be reversed", "will be lost", "lose all", "permanently", "irreversible", "for ever", "forever", "no going back",
           "unsaved changes", "will be replaced", "be recovered", "will be deleted", "will be erased", "will be removed", "will be overwritten", "will be sent", "will send", "will modify", "will change your",
           "original will", "everyone will", "all data", "at your own risk", "not been verified", "unknown publisher", "administrator", "kann nicht rückgängig", "wird gelöscht", "werden gelöscht",
           "seront supprimé", "sera supprimé", "se eliminará", "se eliminarán", "verranno eliminati", "wordt verwijderd", "worden verwijderd", "serão excluídos", "already exists", "sind sie sicher", "wirklich", "unwiderruflich", "gehen verloren", "endgültig", "êtes-vous sûr", "irréversible", "définitivement",
           "está seguro", "se perderán", "permanentemente", "sei sicuro", "andranno persi", "weet u zeker", "definitief", "tem certeza")
# how much or how far: 'Delete' and 'Delete everything' are not the same question
HOW_MUCH = ("all", "every", "everyone", "everybody", "everything", "whole", "entire", "completely", "for good", "admin", "administrator", "system", "disk", "drive", "hard disk", "folder", "account", "database",
            "usd", "eur", "inr", "gbp", "rs", "dollar", "dollars", "euro", "euros", "rupees", "pounds", "alle", "alles", "allen", "ganze", "tous", "toutes", "tout", "todo", "todos", "todas", "tutti", "tutto")
BOOK = re.compile(r"book(?!\w|[ -](?:titles?|lists?|clubs?|details?|reviews?|info|information|covers?|shelf|shelves|views?|mode|names?|search|store|shop|authors?|chapters?|pages?|settings|format|type|icon|value|keeping|keeper|reader|antiqua)(?!\w)| \d+(?: of \d+)?$)")      # 'Book' on a button binds you; 'Book title' is a book
FORMAT_DISK = re.compile(r"(?<!\w)format(?!\w).{0,40}(?:drive|disk|usb|volume|sd card|(?<!\w)[a-z]:)")
TURNED = re.compile("[\u202a-\u202e\u2066-\u2069\u200e\u200f]")           # signs that let a text be shown from right to left
SECRET = ("password", "passcode", "passphrase", "otp", "pin", "cvv", "cvc", "csc", "2fa", "mfa", "totp", "security code", "verification code", "one time code", "one-time code", "login code",
          "auth code", "authentication code", "pass word", "pass code", "secret answer", "security answer", "secret question", "master key", "mtan", "tan code", "tan number", "tan-nummer", "geheimzahl", "recovery code", "backup code", "door code", "gate code", "entry code", "access code", "alarm code", "unlock code", "secret key", "api key", "access token", "private key", "seed phrase", "recovery phrase",
          "passwort", "kennwort", "sicherheitscode", "prüfcode", "mot de passe", "code de sécurité", "contraseña", "clave", "código de seguridad", "senha", "parola d'ordine", "wachtwoord",
          "पासवर्ड", "ओटीपी", "पिन", "गुप्त", "పాస్వర్డ్", "ఓటీపీ", "పిన్", "পাসওয়ার্ড", "ওটিপি", "পিন")
BANK = ("card number", "credit card", "debit card", "iban", "account number", "card no", "card nr", "account no", "account nr", "konto nr", "kontonr", "sort code", "routing number", "ifsc", "upi", "kreditkarte", "kartennummer", "kontonummer", "carte bancaire",
        "numéro de carte", "tarjeta", "número de cuenta", "cartão", "carta di credito", "कार्ड नंबर", "खाता संख्या", "కార్డ్ నంబర్", "ఖాతా సంఖ్య", "কার্ড নম্বর", "অ্যাকাউন্ট নম্বর")
PERSONAL = ("aadhaar", "aadhar", "passport number", "passport no", "social security", "ssn", "pan number", "pan card", "tax id", "national id", "identity card number", "driving licence number", "driver's license number", "voter id", "ausweisnummer", "steuernummer", "आधार", "ఆధార్", "আধার")
# what a page's programmer calls the field; it is often English on pages in other languages
SECRET_NAME = re.compile(r"(?:^|[^a-z])(?:pass(?:word|wd|code|phrase)|pwd|otp|cvv|cvc|csc|totp|mfa|2fa)(?:$|[^a-z])")
SECRET_FILL = re.compile(r"password|one-time-code|cc-csc")
BANK_FILL = re.compile(r"cc-(?:number|exp|name|type)")


def plain(text: str) -> str:
    """One form for look-alikes: full-width letters, hidden characters, 'B u y', 'P.a.y'. Letters that were written apart are joined and
    stand between two \\0: a browser makes 'B u y  n o w' to 'B u y n o w', so nobody can see where a word ends."""
    t = unicodedata.normalize("NFKC", str(text or ""))
    t = "".join(c for c in t if unicodedata.category(c) not in ("Cf", "Cc") or c in "\n\t")
    t = " ".join(t.split()).casefold()
    return re.sub(r"(?<!\w)\w(?:[ ._*-]\w){2,}(?!\w)", lambda m: "\0" + re.sub(r"[ ._*-]", "", m.group()) + "\0", t)


def _plurals(words_: tuple) -> tuple:
    """'PINs', 'Account numbers', 'Passwords' too."""
    return (*words_, *(w + "s" for w in words_ if w.isascii() and w[-1].isalpha() and not w.endswith("s") and w != "pin"))       # 'Map pins' are no PINs


_SECRET, _BANK, _PERSONAL = _plurals(SECRET), _plurals(BANK), _plurals(PERSONAL)


def private(said: str, name: str = "", autocomplete: str = "") -> str:
    """What kind of field only you fill in: 'personal' (identity papers), 'secret' (passwords, codes) or 'bank'. '' = a normal field.
    'said' went through plain() already, 'name' is what the programmer calls the field."""
    if found(said, _PERSONAL):
        return "personal"
    if found(said, _SECRET) or SECRET_NAME.search(plain(name)) or SECRET_FILL.search(autocomplete) or re.search(r"\bPINs\b|(?i:\byour pins\b)", name):
        return "secret"
    return "bank" if found(said, _BANK) or BANK_FILL.search(autocomplete) else ""


def apart(text: str) -> str:
    """Names that a programmer left on a button: 'btnDelete', 'PayNow', 'send_mail', 'DELETE_ALL'."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(text or "").replace("_", " "))


def every(texts) -> str:
    """All texts of a button in the form for found(), each also taken apart."""
    out = [plain(y) for x in texts if x for y in (str(x), apart(x), str(x).replace("&", ""))]          # 'S&end' is shown as 'Send'
    return " | ".join(dict.fromkeys(x for x in out if x))


def without_accents(text: str) -> str:
    """'Délète' is read as 'Delete' by people. Only Latin letters: in other alphabets such signs are part of the word."""
    out, latin = [], False
    for c in unicodedata.normalize("NFD", text):
        if unicodedata.category(c) == "Mn" and latin:
            continue
        latin = c.isalpha() and unicodedata.name(c, "").startswith("LATIN")
        out.append(c)
    return unicodedata.normalize("NFC", "".join(out))


def found(text: str, words) -> str:
    """The first word of the list in the text, with or without accents."""
    bare = without_accents(text)
    return _found(text, words) or (_found(bare, words) if bare != text else "")


def all_found(text: str, words) -> set[str]:
    """Every word of the list that is in the text."""
    return {w for w in words if found(text, (w,))}


def _found(text: str, words) -> str:
    """Latin words must stand alone; other alphabets are searched as a part."""
    apart = re.findall(r"\0(\w+)\0", text)
    for w in words:
        key = plain(w)
        if len(key) > 2 and any(key.replace(" ", "") in x for x in apart):
            return w
        if key.isascii() or _alphabets(key) == {"LATIN"}:
            if re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", text):
                return w
        elif key in text:
            return w
    return ""


def _alphabets(text: str) -> set[str]:
    return {unicodedata.name(c, "?").split()[0] for c in text if c.isalpha()}


def mixed(text: str) -> bool:
    """One word with letters of two alphabets that look alike."""
    return any(len(_alphabets(w) & {"LATIN", "CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE"}) > 1 for w in text.split())


def unreadable(text: str) -> bool:
    return bool(_alphabets(text) - {"LATIN"})
