"""Setup only: puts the small language model for the meaning search into KIRO's private folder (about 135 MB, once).

    python -m kiro.memory.get_model

KIRO itself never downloads anything. The address and the fingerprint of each file are fixed in embedder.py. A file with another
fingerprint is thrown away.
"""
import hashlib
import sys
import urllib.request

from . import embedder
from .hybrid import MODEL


def _load(address: str, to) -> str:
    """Saves the file and returns its fingerprint."""
    h = hashlib.sha256()
    with urllib.request.urlopen(address, timeout=60) as web, open(to, "wb") as out:
        while block := web.read(1 << 20):
            h.update(block)
            out.write(block)
    return h.hexdigest()


def get(name: str = MODEL, say=print) -> bool:
    try:
        embedder.check_files(name)
        say(f"{name} is already there.")
        return True
    except embedder.ModelMissing:
        pass
    try:
        import truststore                       # Windows' own list of certificates, needed when Norton or a company checks HTTPS
        truststore.inject_into_ssl()
    except ImportError:
        pass
    spec, folder = embedder.MODELS[name], embedder.folder(name)
    folder.mkdir(parents=True, exist_ok=True)
    for file, want in spec["sha256"].items():
        part, problem = folder / (file + ".part"), ""
        for _ in range(5):                      # on this PC a virus scanner cut 9 of 25 long downloads
            say(f"Getting {file} ...")
            try:
                if _load(spec["from"] + spec["there"].get(file, file), part) == want:
                    part.replace(folder / file)
                    break
                problem = "it is not the expected file"
            except OSError as e:
                problem = f"the download broke off ({e})"
        else:
            part.unlink(missing_ok=True)
            say(f"{file} was not installed: {problem}. KIRO works without it, with the word search alone. Run setup.ps1 again later.")
            return False
    say("Done.")
    return True


if __name__ == "__main__":
    sys.exit(0 if get() else 1)
