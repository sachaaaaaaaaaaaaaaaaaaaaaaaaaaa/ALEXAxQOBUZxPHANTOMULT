"""Journal local du foyer. Les données de chaque ligne sont protégées par Windows."""
from contextlib import contextmanager, closing
from contextvars import ContextVar
from datetime import datetime
import hashlib
import json
import re
import secrets
import sqlite3
import time
import unicodedata

from connexion_pc import _dpapi, charger_profil, dossier_pc, ErreurPC


LIMITE = 1000
DUREE = 24 * 3600
CAPTURE = 30 * 60
SOURCES = ("Alexa", "Dialogue", "Relais", "Music Assistant", "Qobuz", "Sendspin",
           "Tunnel", "Home Assistant", "Micro", "Windows", "Audio")
_NIVEAUX = ("info", "ok", "alerte", "erreur")
_SUIVI = ContextVar("journal_studio_maison", default=None)
_MASQUE = "[masqué]"
# Les appelants choisissent les champs. Ce second filtre évite d'inscrire une
# valeur sensible dictée par erreur ou renvoyée dans un libellé de média.
_SECRET = re.compile(
    r"(?i)\b(?:authorization|bearer|password|mot de passe|jeton|token|secret|api[_ -]?key|cookie)\b.*|"
    r"\b(?:https?|wss?|file)://\S+|\b(?:[a-z]:[\\/]|\\\\)\S+|\b(?:\d{1,3}\.){3}\d{1,3}\b|"
    r"\b(?:[a-f\d]{0,4}:){3,}[a-f\d:]+|\b(?:amzn1\.|eyJ)[\w./+=-]+|"
    r"\b[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}\b|[\w.+-]+@[\w.-]+|"
    r"\b[\w+/=-]{28,}\b|\b\d{9,}\b")


def _portee(profil):
    valeurs = [profil.get(k) for k in ("serveur", "skill", "qobuz", "compte")]
    if not all(isinstance(v, str) and v for v in valeurs[:3]):
        raise ErreurPC("Associez le foyer avant de consulter les logs.")
    valeurs.append((profil.get("acces_ma") or {}).get("compte"))
    return hashlib.sha256(json.dumps(valeurs).encode()).hexdigest()


def cle_logs(profil):
    return _portee(profil)[:20]


def _texte(texte, profil, taille):
    if not isinstance(texte, str):
        return ""
    # Ne pas tronquer un jeton avant de l'avoir masqué.
    if len(texte) > 4096:
        return "[texte trop long]"
    texte = " ".join("".join(c if unicodedata.category(c)[0] != "C" else " " for c in texte).split())
    for k in ("jeton", "compte", "skill", "serveur", "qobuz", "adresse", "lecteur"):
        secret = profil.get(k)
        if isinstance(secret, str) and len(secret) >= 5:
            texte = texte.replace(secret, _MASQUE)
    texte = _SECRET.sub(_MASQUE, texte)
    return texte[:taille] + ("…" if len(texte) > taille else "")


def _base(cle, *, lecture=False):
    chemin = dossier_pc() / ("logs-" + cle + ".sqlite3")
    for suffixe in ("", "-journal", "-wal", "-shm"):
        fichier = chemin.with_name(chemin.name + suffixe)
        if fichier.is_symlink() or (hasattr(fichier, "is_junction") and fichier.is_junction()):
            raise ErreurPC("Dossier des logs indisponible.")
    db = sqlite3.connect(chemin, timeout=0.25 if lecture else 0.035)
    try:
        # Un verrou court. Les journaux n'ont jamais priorité sur le lecteur.
        db.execute("PRAGMA secure_delete=ON")
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("CREATE TABLE IF NOT EXISTS traces (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                   "instant INTEGER NOT NULL, contenu BLOB NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS options (id INTEGER PRIMARY KEY, debut INTEGER NOT NULL)")
        return db
    except Exception:
        db.close()
        raise


def _purger(db, maintenant):
    db.execute("DELETE FROM traces WHERE instant<=? OR instant>?", (maintenant - DUREE*1000, maintenant+60000))
    db.execute("DELETE FROM traces WHERE id <= (SELECT id FROM traces ORDER BY id DESC LIMIT 1 OFFSET ?)",
               (LIMITE,))


def _restant(db, maintenant):
    ligne = db.execute("SELECT debut FROM options WHERE id=1").fetchone()
    if not ligne:
        return 0
    if not 0 <= maintenant - ligne[0] < CAPTURE * 1000:
        db.execute("DELETE FROM options WHERE id=1")
        return 0
    return CAPTURE - (maintenant - ligne[0]) // 1000


def _contexte(profil, session=None, tour=None):
    cle = _portee(profil)
    if not (dossier_pc() / "lecteur.dpapi").is_file() or _portee(charger_profil()) != cle:
        return None
    conversation = ""
    if isinstance(session, str) and re.fullmatch("[a-f0-9]{64}", session):
        conversation = hashlib.sha256((cle + session).encode()).hexdigest()[:10]
    if not isinstance(tour, str) or not re.fullmatch("[a-f0-9]{12}", tour):
        tour = secrets.token_hex(6)
    return profil, cle, conversation, tour


@contextmanager
def suivi(profil=None, *, session=None, tour=None):
    """Associer les événements imbriqués. Une panne de journal ne bloque jamais une action."""
    try:
        contexte = _contexte(profil if profil is not None else charger_profil(), session, tour)
    except Exception:
        contexte = None
    marque = _SUIVI.set(contexte)
    try:
        yield
    finally:
        _SUIVI.reset(marque)


def en_cours():
    return _SUIVI.get() is not None


def noter(source, titre, detail="", niveau="info", *, prive="", duree_ms=None, code=None, profil=None):
    """N’accepte pas d’objet de requête, d’exception, de jeton ou de réponse HTTP brute."""
    try:
        contexte = _SUIVI.get()
        if profil is not None and (not contexte or _portee(profil) != contexte[1]):
            contexte = _contexte(profil)
        if not contexte or source not in SOURCES or niveau not in _NIVEAUX:
            return
        foyer, cle, session, tour = contexte
        maintenant = time.time_ns() // 1_000_000
        with closing(_base(cle)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            contenu = dict(foyer=cle, session=session, tour=tour, source=source, niveau=niveau,
                           titre=_texte(titre, foyer, 96), detail=_texte(detail, foyer, 300))
            if _restant(db, maintenant) and prive:
                contenu["prive"] = _texte(prive, foyer, 700)
            if type(duree_ms) in (float, int) and 0 <= duree_ms <= 86_400_000:
                contenu["duree_ms"] = round(duree_ms)
            if type(code) is int and 100 <= code <= 599:
                contenu["code"] = code
            donnees = _dpapi(json.dumps(contenu, ensure_ascii=False).encode(), True)
            db.execute("INSERT INTO traces(instant,contenu) VALUES(?,?)", (maintenant, donnees))
            _purger(db, maintenant)
    except Exception:
        # Y compris sur disque plein ou profil verrouillé. stdout/stderr sont
        # les canaux du protocole Alexa et ne doivent jamais servir de secours.
        return


def consulter(profil, requete):
    """Interface du bureau local, sans accès par le tunnel Alexa."""
    cle = _portee(profil)
    operation = requete.get("operation", "lire")
    repere = cle[:20]
    apres = requete.get("apres", 0)
    if (operation not in ("lire", "activer", "arreter", "effacer")
            or type(apres) is not int or not 0 <= apres < 2**63):
        raise ErreurPC("Commande de journal invalide.")
    if operation != "lire" and requete.get("cle") != repere:
        raise ErreurPC("Le foyer a changé. Actualisez les logs.")
    if requete.get("cle") != repere:
        apres = 0
    maintenant = time.time_ns() // 1_000_000
    try:
        with closing(_base(cle, lecture=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if _portee(charger_profil()) != cle:
                raise ErreurPC("Le foyer a changé. Actualisez les logs.")
            if operation == "effacer":
                db.execute("DELETE FROM traces")
            if operation in ("arreter", "effacer"):
                db.execute("DELETE FROM options")
            if operation == "activer":
                db.execute("INSERT OR REPLACE INTO options(id,debut) VALUES(1,?)", (maintenant,))
            _purger(db, maintenant)
            secondes = _restant(db, maintenant)
            premier, dernier, total = db.execute("SELECT MIN(id),MAX(id),COUNT(*) FROM traces").fetchone()
            lignes = db.execute("SELECT id,instant,contenu FROM traces WHERE id>? ORDER BY id", (apres,)).fetchall()
        # Libérer le verrou avant le déchiffrement des données d'affichage.
        resultats = []
        ignores = 0
        for identifiant, instant, chiffre in lignes:
            try:
                evenement = json.loads(_dpapi(chiffre, False))
                if evenement.pop("foyer") != cle:
                    raise ValueError
                date = datetime.fromtimestamp(instant / 1000).isoformat(timespec="milliseconds")
                resultats.append(dict(evenement, id=identifiant, date=date))
            except (ErreurPC, KeyError, TypeError, ValueError, AttributeError, OSError):
                ignores += 1
        return dict(ok=True, message="", cle=repere, secondes=secondes, premier=premier or 0,
                    dernier=dernier or 0, total=total, ignores=ignores, evenements=resultats)
    except (sqlite3.Error, OSError):
        raise ErreurPC("Journal local indisponible. Réessayez dans quelques instants.") from None
