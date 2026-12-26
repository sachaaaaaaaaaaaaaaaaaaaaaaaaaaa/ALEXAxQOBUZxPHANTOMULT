"""Connexion Windows à Music Assistant sur un réseau privé de confiance."""
import ctypes
from ctypes import wintypes
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import IPv4Address, IPv4Network
import json
import os
from pathlib import Path
import secrets
import shutil
import time
from urllib.parse import parse_qs, urlsplit
import webbrowser


RUNTIME = Path(__file__).resolve().parents[1] / "runtime"


def runtime_embarque():
    return RUNTIME.is_dir()


def runtime_alexa():
    """Les programmes livrés avec l’application sont séparés du profil Windows."""
    return RUNTIME / "alexa" if runtime_embarque() else dossier_pc().parent


def node_pc():
    if not runtime_embarque():
        return shutil.which("node")
    exe = RUNTIME / "node" / "node.exe"
    return str(exe) if exe.is_file() else None


def script_ask():
    return runtime_alexa() / "outils" / "node_modules" / "ask-cli" / "dist" / "bin" / "ask.js"


class ErreurPC(Exception):
    """Message sans URL d’autorisation, jeton ni réponse brute du serveur."""


def dossier_pc():
    dossier = (Path(os.environ["LOCALAPPDATA"]) / "StudioMaison" / "Alexa" / "pc").resolve()
    if dossier.is_relative_to(Path(__file__).resolve().parents[1]) or any(
            (p / ".git").exists() for p in (dossier, *dossier.parents)):
        raise ErreurPC("Le dossier privé du lecteur doit être hors de Git.")
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier


def adresse_privee(adresse):
    ip = IPv4Address(adresse)
    if not any(ip in IPv4Network(bloc) for bloc in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ErreurPC("Adresse IPv4 privée de la machine Home Assistant attendue.")
    return str(ip)


# Les chemins et objets reçus ne sont jamais recopiés dans le journal.
_OPERATIONS = frozenset({
    "info", "providers", "players/all", "players/get", "config/players/get_value",
    "music/search", "music/favorites/add_item", "players/cmd/volume_set", "players/cmd/volume_mute",
    "player_queues/get", "player_queues/items", "player_queues/play_media", "player_queues/play",
    "player_queues/pause", "player_queues/stop", "player_queues/next", "player_queues/previous",
    "player_queues/shuffle", "player_queues/repeat", "player_queues/transfer",
})
_GENRES = {"track": "titre", "artist": "artiste", "album": "album", "playlist": "playlist"}
_ECHECS = {
    "non_envoye": "Délai dépassé avant envoi.",
    "refus": "Requête HTTP refusée.",
    "identite": "Identité du serveur non confirmée.",
    "delai": "Délai de réponse dépassé.",
    "connexion": "Connexion interrompue.",
    "reponse_invalide": "Réponse illisible.",
    "trop_longue": "Réponse trop longue.",
    "erreur_ma": "Music Assistant a signalé un échec de la commande.",
}


def _resume_api(operation, objet):
    if operation == "info":
        return "Identité du serveur vérifiée."
    if operation == "music/search" and isinstance(objet, dict):
        totaux = []
        for genre, nom in _GENRES.items():
            items = objet.get(genre + "s")
            if isinstance(items, list):
                totaux.append(f"{len(items)} {nom}{'s' if len(items) > 1 else ''}")
        return " · ".join(totaux) or "Aucune liste de résultats."
    if operation in ("players/get", "player_queues/get") and isinstance(objet, dict):
        etat = objet.get("playback_state") if operation == "players/get" else objet.get("state")
        etats = {"playing": "En lecture", "paused": "En pause", "idle": "Au repos"}
        infos = [etats[etat]] if isinstance(etat, str) and etat in etats else []
        niveau = objet.get("volume_level")
        if type(niveau) is int and 0 <= niveau <= 100:
            infos.append(f"volume {niveau} %")
        if objet.get("volume_muted") is True:
            infos.append("sourdine")
        nombre = objet.get("items")
        if operation == "player_queues/get" and type(nombre) is int and 0 <= nombre <= 1_000_000:
            infos.append(f"{nombre} élément{'s' if nombre > 1 else ''}")
        if infos:
            return " · ".join(infos)
    if operation in ("players/all", "providers", "player_queues/items") and isinstance(objet, list):
        return f"{len(objet)} élément{'s' if len(objet) > 1 else ''}"
    return "Réponse reçue."


def _fin_api(trace, bilan, statut=None, objet=None, etape=None):
    if not trace:
        return
    try:
        noter, source, operation, debut = trace
        duree = round((time.perf_counter() - debut) * 1000)
        if bilan == "ok":
            detail = _resume_api(operation, objet)
        elif statut in (401, 403):
            detail = "Accès refusé par Music Assistant."
        else:
            detail = _ECHECS[bilan]
            if bilan in ("delai", "connexion") and etape:
                detail += " Envoi non confirmé." if etape == "envoi" else " Requête déjà envoyée."
        sens = "Réponse" if statut is not None else "Échec"
        noter(source, sens + " · " + operation, detail,
              niveau="ok" if bilan == "ok" else "erreur", code=statut, duree_ms=duree)
    except Exception:
        pass  # Une indisponibilité du journal ne modifie jamais la réponse du lecteur.


class MusicAssistant:
    def __init__(self, adresse, jeton=None, delai=6, *, lecture_envoyee=None):
        self.adresse = adresse_privee(adresse)
        self.jeton = jeton
        self.fin = time.monotonic() + delai
        self.lecture_envoyee = lecture_envoyee

    def _debut_api(self, commande, args):
        try:
            from journal_pc import en_cours, noter
            if not en_cours():
                return None
            operation = commande if commande in _OPERATIONS else "autre opération"
            source = "Qobuz" if operation == "music/search" else "Music Assistant"
            detail = "GET" if operation == "info" else "POST"
            prive = ""
            if operation == "music/search":
                types = args.get("media_types")
                if isinstance(types, list) and len(types) == 1 and types[0] in _GENRES:
                    detail += " · Recherche par " + _GENRES[types[0]] + " via Music Assistant"
                texte = args.get("search_query")
                if (isinstance(texte, str) and texte.isprintable() and len(texte) <= 120
                        and not any(c in texte for c in "/\\:") and not (self.jeton and self.jeton in texte)):
                    prive = texte
            elif operation == "players/cmd/volume_set":
                niveau = args.get("volume_level")
                if type(niveau) is int and 0 <= niveau <= 100:
                    detail += f" · Volume demandé {niveau} %"
            elif operation == "players/cmd/volume_mute" and type(args.get("muted")) is bool:
                detail += " · Activer la sourdine" if args["muted"] else " · Désactiver la sourdine"
            elif operation == "player_queues/play_media":
                if args.get("option") == "replace":
                    detail += " · Remplacer la file"
                elif args.get("option") == "add":
                    detail += " · Ajouter à la file"
            noter(source, "Requête · " + operation, detail, prive=prive)
            return noter, source, operation, time.perf_counter()
        except Exception:
            return None  # Les journaux sont facultatifs, y compris au démarrage.

    def verifier_serveur(self, attendu=None):
        # Détecter une réattribution DHCP avant le premier envoi du jeton.
        trace = self._debut_api("info", {})
        statut, bilan = None, "connexion"
        connexion = HTTPConnection(self.adresse, 8095, timeout=2)
        try:
            connexion.request("GET", "/info")
            reponse = connexion.getresponse()
            statut = reponse.status
            info = json.loads(reponse.read(65536)) if reponse.status == 200 else {}
            identifiant = info.get("server_id") if isinstance(info, dict) else None
            if not isinstance(identifiant, str) or not identifiant or (attendu and attendu != identifiant):
                bilan = "identite" if statut == 200 else "refus"
                raise ErreurPC("Le serveur Music Assistant a changé. Vérifiez la VM avant de reconnecter le PC.")
            bilan = "ok"
            return identifiant
        except (HTTPException, OSError, ValueError) as erreur:
            if isinstance(erreur, TimeoutError):
                bilan = "delai"
            elif isinstance(erreur, ValueError):
                bilan = "reponse_invalide"
            raise ErreurPC("Impossible d’identifier le serveur Music Assistant.") from None
        finally:
            connexion.close()
            _fin_api(trace, bilan, statut)

    def __call__(self, commande, **args):
        trace = self._debut_api(commande, args)
        debut = time.monotonic()
        reste = self.fin - debut
        recherche = commande == "music/search"
        lecture = commande == "player_queues/play_media" and args.get("option") == "replace"
        suivre = self.lecture_envoyee is not None and (recherche or lecture)
        if reste < 0.15:
            _fin_api(trace, "non_envoye")
            if suivre:
                raise ErreurPC("La préparation a pris trop de temps. Aucune lecture envoyée.")
            raise ErreurPC("Délai dépassé. Vérifiez le lecteur avant de répéter.")
        entetes = {"Content-Type": "application/json"}
        if self.jeton:
            entetes["Authorization"] = "Bearer " + self.jeton
        corps = json.dumps({"message_id": secrets.token_hex(8), "command": commande, "args": args})
        connexion = HTTPConnection(self.adresse, 8095, timeout=reste)
        etape, bilan = "envoi", "refus"
        statut = objet = None
        try:
            connexion.request("POST", "/api", corps, entetes)
            etape = "attente"
            if lecture and suivre:
                # Aucun délai supplémentaire pour décider ou envoyer un ordre.
                # Seule la réponse à cet unique POST peut dépasser les 6 secondes.
                self.lecture_envoyee()
                if connexion.sock is not None:
                    connexion.sock.settimeout(max(0.15, self.fin + 10 - time.monotonic()))
            reponse = connexion.getresponse()
            statut = reponse.status
            if reponse.status in (401, 403):
                raise ErreurPC("Autorisez à nouveau Music Assistant sur ce PC.")
            if not 200 <= reponse.status < 300:
                raise ErreurPC(f"Music Assistant a refusé la commande (HTTP {reponse.status}).")
            etape = "reception"
            data = reponse.read(4 * 1024 * 1024 + 1)
            if len(data) > 4 * 1024 * 1024:
                bilan = "trop_longue"
                raise ErreurPC("Réponse trop longue de Music Assistant.")
            etape = "decodage"
            objet = json.loads(data) if data else None
            if isinstance(objet, dict) and objet.get("error_code"):
                bilan = "erreur_ma"
                raise ErreurPC("La commande a échoué dans Music Assistant.")
            bilan = "ok"
            return objet
        except TimeoutError:
            bilan = "delai"
            if recherche:
                raise ErreurPC("La recherche Qobuz a pris trop de temps.") from None
            if lecture and etape != "envoi":
                raise ErreurPC("Lecture envoyée mais pas encore confirmée. Vérifiez le lecteur avant de répéter.") from None
            raise ErreurPC("Music Assistant tarde à répondre. Vérifiez le lecteur avant de répéter.") from None
        except ValueError:
            bilan = "reponse_invalide"
            raise ErreurPC("Réponse illisible de Music Assistant. Vérifiez le lecteur avant de répéter.") from None
        except (HTTPException, OSError):
            bilan = "connexion"
            if lecture and etape != "envoi":
                raise ErreurPC("Connexion interrompue après envoi. Vérifiez la lecture avant de répéter.") from None
            raise ErreurPC("La connexion à Music Assistant a été interrompue.") from None
        finally:
            connexion.close()
            if suivre:
                _diagnostic_lecture("recherche" if recherche else "lecture", etape, bilan, debut)
            _fin_api(trace, bilan, statut, objet, etape)


def _diagnostic_lecture(operation, etape, bilan, debut):
    """Dernier incident local seulement. Aucun argument, titre, identifiant ou contenu réseau."""
    duree = round((time.monotonic() - debut) * 1000)
    if bilan == "ok" and duree < 4000:
        return
    try:
        fichier = dossier_pc() / "delai-lecture.json"
        temporaire = fichier.with_suffix("." + secrets.token_hex(8) + ".part")
        try:
            temporaire.write_text(json.dumps(dict(operation=operation, etape=etape,
                                                   bilan=bilan, duree_ms=duree)), encoding="ascii")
            temporaire.replace(fichier)
        finally:
            temporaire.unlink(missing_ok=True)
    except (OSError, ErreurPC):
        pass  # Ne jamais faire échouer une commande à cause du diagnostic.


class _Blob(ctypes.Structure):
    _fields_ = [("taille", wintypes.DWORD), ("donnees", ctypes.c_void_p)]


def _dpapi(data, proteger):
    # DPAPI de l’utilisateur Windows actuel. Aucun jeton en clair dans un fichier ou un argument.
    tampon = ctypes.create_string_buffer(data)
    source = _Blob(len(data), ctypes.addressof(tampon))
    sortie = _Blob()
    fonction = (ctypes.windll.crypt32.CryptProtectData if proteger
                else ctypes.windll.crypt32.CryptUnprotectData)
    if not fonction(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(sortie)):
        raise ErreurPC("Impossible d’utiliser le profil privé de cette session Windows.")
    try:
        return ctypes.string_at(sortie.donnees, sortie.taille)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(sortie.donnees))


def enregistrer_profil(profil):
    data = _dpapi(json.dumps(profil).encode(), True)
    chemin = dossier_pc() / "lecteur.dpapi"
    temporaire = chemin.with_suffix("." + secrets.token_hex(8) + ".part")
    temporaire.write_bytes(data)
    temporaire.replace(chemin)


def charger_profil():
    fichier = dossier_pc() / "lecteur.dpapi"
    if not fichier.is_file():
        raise ErreurPC("Connectez d’abord le lecteur dans le lanceur Studio Maison.")
    return json.loads(_dpapi(fichier.read_bytes(), False))


class _Retour(BaseHTTPRequestHandler):
    timeout = 3

    def log_message(self, *args):
        pass

    def do_GET(self):
        url = urlsplit(self.path)
        codes = parse_qs(url.query, keep_blank_values=True).get("code", [])
        if (self.headers.get("Host") != self.server.hote or url.path != self.server.chemin
                or len(codes) != 1 or not 16 <= len(codes[0]) <= 4096
                or not codes[0].isascii() or not codes[0].isprintable()):
            self.send_error(400)
            return
        self.server.jeton = codes[0]
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(("<!doctype html><meta charset=utf-8><title>Studio maison</title>"
                           "<script>history.replaceState(null,'','/')</script>"
                           "<h1>Studio maison</h1><p>Autorisation reçue. Vous pouvez fermer cet onglet."
                           " Si vous utilisez le lecteur Web, gardez son onglet ouvert.</p>").encode())


def autoriser(adresse):
    """Recevoir une nouvelle session MA par le flux Home Assistant officiel."""
    adresse = adresse_privee(adresse)
    with HTTPServer(("127.0.0.1", 0), _Retour) as serveur:
        serveur.hote = f"127.0.0.1:{serveur.server_port}"
        serveur.chemin = "/" + secrets.token_urlsafe(24)
        serveur.jeton = None
        serveur.timeout = 1
        retour = "http://" + serveur.hote + serveur.chemin
        auth = MusicAssistant(adresse)("auth/authorization_url",
                                        provider_id="homeassistant", return_url=retour)
        lien = auth.get("authorization_url") if isinstance(auth, dict) else None
        if not lien:
            raise ErreurPC("L’autorisation via Home Assistant est indisponible.")
        url = urlsplit(lien)
        if (url.scheme != "http" or url.hostname != adresse or url.port not in (None, 80, 8123)
                or url.username is not None or url.password is not None or url.path != "/auth/authorize"):
            raise ErreurPC("Le serveur de connexion ne correspond pas à la VM indiquée.")
        print("Confirmez la connexion locale dans Home Assistant.", flush=True)
        if not webbrowser.open(lien):
            raise ErreurPC("Impossible d’ouvrir le navigateur.")
        limite = time.monotonic() + 300
        while time.monotonic() < limite and serveur.jeton is None:
            serveur.handle_request()
        if not serveur.jeton:
            raise ErreurPC("Délai de connexion écoulé.")
        return serveur.jeton
