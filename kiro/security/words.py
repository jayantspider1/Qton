"""Words on buttons and fields, in more languages and in disguise. Only an ADDITION to config/security_policy.json: it can make a
decision stricter, never softer.

A list can never hold every language. So there are two rules that need no list: a button in an alphabet that KIRO's rules cannot
read always asks, and a word that mixes alphabets (a Cyrillic 'a' in 'Pay') always asks.
"""
import re
import unicodedata

PAY = ("kaufen", "jetzt kaufen", "bezahlen", "zahlen", "zahlungspflichtig", "bestellen", "bestellung", "spenden", "überweisen", "buchen", "payer", "acheter", "commander",
       "achat", "réserver", "virement", "comprar", "pagar", "pago", "compra", "pedido", "donar", "transferir", "reservar", "acquista", "paga", "ordina", "compre",
       "koop", "kopen", "betalen", "bestel", "खरीद", "ख़रीद", "भुगतान", "ऑर्डर", "पेमेंट", "दान करें", "बुक करें", "కొన", "చెల్లి", "ఆర్డర్", "పేమెంట్", "బుక్ చేయ", "কিনুন", "পেমেন্ট",
       "অর্ডার", "পরিশোধ", "বুক করুন")
ACT = ("senden", "absenden", "löschen", "entfernen", "bestätigen", "zustimmen", "akzeptieren", "annehmen", "registrieren", "abonnieren", "teilen", "veröffentlichen", "hochladen",
       "speichern", "abmelden", "envoyer", "supprimer", "confirmer", "accepter", "partager", "publier", "s'inscrire", "enviar", "eliminar", "borrar", "confirmar", "aceptar",
       "compartir", "publicar", "registrarse", "invia", "elimina", "conferma", "accetta", "verzenden", "verwijderen", "bevestigen", "accepteren")
SECRET = ("password", "passcode", "passphrase", "otp", "pin", "cvv", "cvc", "csc", "2fa", "mfa", "totp", "security code", "verification code", "one time code", "one-time code", "login code",
          "auth code", "authentication code", "recovery code", "backup code", "secret key", "api key", "access token", "private key", "seed phrase", "recovery phrase",
          "passwort", "kennwort", "sicherheitscode", "prüfcode", "mot de passe", "code de sécurité", "contraseña", "clave", "código de seguridad", "senha", "parola d'ordine", "wachtwoord",
          "पासवर्ड", "ओटीपी", "पिन", "गुप्त", "పాస్వర్డ్", "ఓటీపీ", "పిన్", "পাসওয়ার্ড", "ওটিপি", "পিন")
BANK = ("card number", "credit card", "debit card", "iban", "account number", "sort code", "routing number", "ifsc", "upi", "kreditkarte", "kartennummer", "kontonummer", "carte bancaire",
        "numéro de carte", "tarjeta", "número de cuenta", "cartão", "carta di credito", "कार्ड नंबर", "खाता संख्या", "కార్డ్ నంబర్", "ఖాతా సంఖ్య", "কার্ড নম্বর", "অ্যাকাউন্ট নম্বর")
PERSONAL = ("aadhaar", "aadhar", "passport number", "passport no", "social security", "ssn", "pan number", "pan card", "tax id", "national id", "आधार", "ఆధార్", "আধার")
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


def found(text: str, words) -> str:
    """The first word of the list in the text. Latin words must stand alone; other alphabets are searched as a part."""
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
