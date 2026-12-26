"""Pause et atténuation bornées à une interaction du relais automatique.

Les processus signés et le bureau ne font qu'annoncer les interactions. Le
superviseur vérifie les lecteurs et effectue les transitions hors du délai ASK.
Une interruption n'est jamais récupérée après un redémarrage du superviseur.
"""
from contextlib import contextmanager
import json
import math
import re
import secrets
import threading
import time

from connexion_pc import ErreurPC, MusicAssistant, _dpapi, dossier_pc
from dialogue_pc import contexte_dialogue
from journal_pc import noter, suivi as suivi_journal
from lambda_function import Refus
from memoire_pc import (_empreinte, _foyer, _identite, _lire as lire_memoire,
                        _verifier_profil, _verrou)
from options_pc import _courant, _file
from pieces_pc import _cible, destination
from sendspin_pc import verifier_sortie


_ETAT = "interruption.dpapi"
_GARDE = "interruption-actif.lock"
_INTERVALLE = 0.1
_SILENCE = 18
_ERREURS = (Refus, ErreurPC, OSError, TypeError, KeyError, ValueError, AttributeError)
_ACTIONS = {"Pause", "Arreter", "Reprendre", "Monter", "Baisser", "Volume", "Son",
            "Muet", "Transferer", "Suivant", "Precedent", "Titre", "Artiste",
            "Album", "Playlist", "Musique"}


def _actif(dossier):
    garde = dossier / _GARDE
    if garde.is_file():
        with _verrou(garde, 0) as libre:
            return not libre
    return False


def _signal(dossier, suivi):
    identifiant = suivi["id"]
    if not isinstance(identifiant, str) or not re.fullmatch(r"[a-f0-9]{24}", identifiant):
        raise Refus("Interruption non identifiable.")
    return dossier / ("priorite-" + identifiant + ".stop")


def _revoquer(profil, dossier, zones):
    """Le dernier état est publié atomiquement. Un ordre manuel doit pouvoir
    retirer le droit de reprise même si le superviseur détient encore le verrou.
    Le signal vide ne vise que l'interruption en cours, jamais la suivante.
    """
    try:
        _verifier_profil(profil, dossier)
        etat = json.loads(_dpapi((dossier / _ETAT).read_bytes(), False))
        if etat.get("foyer") != _foyer(profil):
            raise Refus("Le foyer a changé.")
        annule = False
        for zone in zones:
            suivi = etat["pieces"].get(zone)
            if suivi:
                _signal(dossier, suivi).touch()
                annule = True
        return annule
    except FileNotFoundError:
        if not (dossier / _ETAT).exists():
            return False
    except _ERREURS:
        pass
    raise Refus("Impossible d’annuler la reprise. Vérifiez le lecteur et réessayez.")


@contextmanager
def _modifier(profil, dossier):
    """Ne pas conserver le verrou pendant les lectures réseau du superviseur."""
    fichier = dossier / _ETAT
    with _verrou(dossier / "interruption.lock", 0.6) as libre:
        if not libre or not _actif(dossier):
            raise Refus("Interruption indisponible.")
        _verifier_profil(profil, dossier)
        foyer = _foyer(profil)
        etat = {"foyer": foyer, "sessions": {}, "pieces": {}}
        if fichier.exists():
            etat = json.loads(_dpapi(fichier.read_bytes(), False))
            if etat.get("foyer") != foyer:
                raise Refus("Le foyer a changé.")
        avant = json.dumps(etat)
        signaux = []
        for zone, suivi in list(etat["pieces"].items()):
            signal = _signal(dossier, suivi)
            if signal.is_file():
                del etat["pieces"][zone]
                signaux.append(signal)
        yield etat
        apres = json.dumps(etat)
        if avant == apres:
            return
        if not etat["sessions"] and not etat["pieces"]:
            fichier.unlink(missing_ok=True)
        else:
            brouillon = dossier / ("interruption-" + secrets.token_hex(8) + ".part")
            try:
                brouillon.write_bytes(_dpapi(apres.encode(), True))
                brouillon.replace(fichier)
            finally:
                brouillon.unlink(missing_ok=True)
        for signal in signaux:
            signal.unlink(missing_ok=True)


def _zone_session(etat, zone):
    return [s for s in etat["sessions"].values() if zone in s["zones"]]


def ouvrir(profil, session, zones, reglages, local=False):
    """Créer une seule prise en charge par pièce, même avec plusieurs Echo."""
    try:
        mode = reglages.get("mode")
        if mode not in ("pause", "attenuation") or not zones:
            return False
        reduction, delai = reglages.get("reduction", 50), reglages.get("delai", 0)
        reprise, duree = reglages.get("reprise", True), reglages.get("duree", 8)
        if (not isinstance(session, str) or not re.fullmatch("[0-9a-f]{64}", session)
                or not isinstance(zones, list) or len(set(zones)) != len(zones)
                or type(local) is not bool or type(reprise) is not bool
                or type(delai) is not int or not 0 <= delai <= 10
                or type(reduction) is not int or not 20 <= reduction <= 100
                or (local and (type(duree) is not int or not 3 <= duree <= 20))):
            return False
        dossier = dossier_pc()
        if not _actif(dossier):
            return False
        for zone in zones:
            _cible(profil, zone)
        with _modifier(profil, dossier) as etat:
            maintenant = time.monotonic()
            sessions = etat["sessions"]
            if session in sessions:
                return _prolonger(sessions[session], maintenant)
            selection = []
            for zone in zones:
                detenteurs = _zone_session(etat, zone)
                if local and any(not s["local"] for s in detenteurs):
                    continue
                # La session Amazon prend la suite d’une détection locale :
                # pas de deuxième baisse, pas d’attente supplémentaire.
                for s in detenteurs:
                    if s["local"] and not local:
                        s["zones"].remove(zone)
                selection.append(zone)
                if not detenteurs:
                    etat["pieces"][zone] = dict(id=secrets.token_hex(12), debut=maintenant,
                        mode=mode, reduction=reduction, reprise=reprise, sortie=_identite(profil, zone))
            if not selection:
                return False
            sessions[session] = dict(zones=selection, local=local, delai=delai,
                                     fin=maintenant + (duree if local else _SILENCE), fermee=False)
        effet = "Pause" if mode == "pause" else "Atténuation"
        retour = f"reprise après {delai} s" if reprise else "sans reprise automatique"
        noter("Micro" if local else "Audio", "Interruption programmée",
              f"{effet} · {len(selection)} pièce(s) · {retour}.", profil=profil)
        return True
    except _ERREURS:
        noter("Micro" if local else "Audio", "Interruption indisponible",
              "Vérifiez les pièces et la supervision.", "alerte", profil=profil)
        return False


def _prolonger(s, maintenant):
    if not s["fermee"] and not s["local"] and maintenant < s["fin"]:
        s["fin"] = maintenant + _SILENCE
        return True
    return False


def _actualiser(profil, session, fermer):
    try:
        dossier = dossier_pc()
        if not (dossier / _ETAT).is_file() or not _actif(dossier):
            return False
        with _modifier(profil, dossier) as etat:
            s = etat["sessions"].get(session)
            if not s or s["fermee"]:
                return False
            maintenant = time.monotonic()
            if not fermer:
                return _prolonger(s, maintenant)
            s.update(fermee=True, fin=min(maintenant, s["fin"]))
            return True
    except _ERREURS:
        return False


def prolonger(profil, session):
    return _actualiser(profil, session, False)


def terminer(profil, session):
    return _actualiser(profil, session, True)


def _observer(profil, zone, etat):
    """Identifier l’acteur MA et le morceau avant chaque modification du lecteur."""
    piece, lecteur = _cible(profil, zone)
    if etat["sortie"] != _identite(profil, zone):
        raise Refus("La sortie a changé.")
    reglages, _ = contexte_dialogue(profil, None)
    if (zone not in reglages["zones"] or reglages["mode"] != etat["mode"]
            or reglages["reprise"] != etat["reprise"]):
        raise Refus("La configuration de la conversation a changé.")
    service = MusicAssistant(profil["adresse"], profil["jeton"], delai=2)
    service.verifier_serveur(profil["serveur"])
    compte = service("auth/me")["user_id"]
    attendu = (profil.get("acces_ma") or {}).get("compte")
    if not compte or (attendu and attendu != compte):
        raise Refus("Le compte Music Assistant a changé.")
    file = _file(service, lecteur)
    joueur = destination(service, profil, zone)
    etape = joueur.get("playback_state")
    niveau = joueur.get("volume_level")
    if (joueur.get("active_source") != lecteur or joueur.get("powered") is False
            or joueur.get("volume_muted") is not False or file.get("overlay_enabled")
            or type(niveau) is not int or not 0 <= niveau <= piece["plafond"]):
        raise Refus("Vérifiez la sortie et son volume.")
    piste = _courant(file, joueur, profil["qobuz"])
    item = file["current_item"].get("queue_item_id")
    if not isinstance(item, str) or not item or not piste.get("uri"):
        raise Refus("Piste non identifiable.")
    if piece["cle"] == "pc" and profil.get("natif"):
        statut = verifier_sortie(profil["natif"])
        if statut.get("player_volume") != str(niveau) or statut.get("player_muted") != "0":
            raise Refus("Niveau Sendspin non confirmé.")
    signature = _empreinte(compte, lecteur, item, piste["uri"], file.get("items"),
                            file.get("current_index"), piece["plafond"])
    if "signature" in etat and etat["signature"] != signature:
        raise Refus("La lecture a changé.")
    return service, lecteur, signature, niveau, etape, file.get("elapsed_time")


def _ecrire(service, lecteur, valeur):
    # Une seule écriture par pas. Aucune répétition sur réponse inconnue.
    service.fin = min(service.fin, time.monotonic() + 0.45)
    if valeur in ("pause", "play"):
        service("player_queues/" + valeur, queue_id=lecteur)
    else:
        service("players/cmd/volume_set", player_id=lecteur, volume_level=valeur)


def _niveau_suivant(niveau, cible):
    pas = max(1, math.ceil(abs(cible - niveau) / 3))
    return niveau + pas if cible > niveau else niveau - pas


def _transition(profil, zone, suivi, observation, rendre, maintenant):
    """Retourner le maintien du suivi et au plus un événement à écrire hors verrou."""
    service, lecteur, signature, niveau, etape, position = observation
    pause = suivi["mode"] == "pause"
    if "signature" not in suivi:
        if rendre or maintenant - suivi["debut"] > 2 or etape != "playing" or niveau == 0:
            return False, ("Interruption ignorée", "Lecture inactive, volume nul ou délai dépassé.", "info")
        # Une minuterie expirant pendant la pause ne doit pas être contournée
        # par une reprise différée.
        alarme = lire_memoire(profil)["arrets"].get(zone)
        if alarme:
            suivi["arret"] = alarme["fin"]
        suivi.update(signature=signature, original=niveau, attendu=niveau,
                     cible=niveau * (100 - suivi["reduction"]) // 100)
        if pause:
            _ecrire(service, lecteur, "pause")
            suivi["confirmation"] = maintenant + 1
            return True, ("Pause envoyée", "En attente de confirmation du lecteur.", "info")
    if pause and etape == "playing" and maintenant < suivi.get("confirmation", 0):
        return True, None
    if not pause and niveau == suivi.get("precedent") and maintenant < suivi.get("confirmation", 0):
        return True, None
    if etape != ("paused" if pause else "playing") or niveau != suivi["attendu"]:
        return False, ("Reprise annulée", "Le volume ou l’état du lecteur ne correspond plus.", "alerte")
    confirmation = suivi.pop("confirmation", None)
    if rendre and (not suivi["reprise"] or time.time() >= suivi.get("arret", math.inf)):
        motif = "Reprise automatique désactivée." if not suivi["reprise"] else "Minuterie arrivée à échéance."
        return False, ("Reprise ignorée", motif, "info")
    if pause:
        if type(position) in (float, int) and math.isfinite(position):
            if abs(position - suivi.setdefault("position", position)) > 1:
                return False, ("Reprise annulée", "La position a changé pendant la pause.", "alerte")
        if rendre:
            _ecrire(service, lecteur, "play")
            return False, ("Reprise envoyée", "Même piste et volume vérifiés avant l’ordre.", "ok")
        return True, ("Pause confirmée", "Le lecteur est en pause.", "ok") if confirmation else None
    cible = suivi["original"] if rendre else suivi["cible"]
    if niveau != cible:
        suivant = _niveau_suivant(niveau, cible)
        _ecrire(service, lecteur, suivant)
        suivi.update(attendu=suivant, precedent=niveau, confirmation=maintenant + 1)
        if rendre and suivant == cible:
            return False, ("Retour au volume initial envoyé", f"Volume demandé · {cible} %.", "ok")
        if not rendre and niveau == suivi["original"]:
            return True, ("Atténuation démarrée", f"Volume cible · {cible} %.", "info")
    elif not rendre and confirmation:
        return True, ("Atténuation confirmée", f"Volume observé · {niveau} %.", "ok")
    return not rendre or suivi["attendu"] != cible, None


def _traiter(profil, dossier, zone, suivi, interrompu):
    # Une annulation ou un nouvel ordre peut arriver pendant les lectures MA.
    try:
        observation = _observer(profil, zone, suivi)
    except _ERREURS:
        observation = None
    with _modifier(profil, dossier) as etat:
        courant = etat["pieces"].get(zone)
        if not courant or courant["id"] != suivi["id"] or interrompu():
            return
        maintenant = time.monotonic()
        sessions = _zone_session(etat, zone)
        limite = max((s["fin"] + s["delai"] for s in sessions), default=0)
        garder = False
        evenement = ("Interruption abandonnée", "Lecture inactive ou état du lecteur non vérifié." if not observation
                     else "Interaction terminée ou délai dépassé.", "alerte")
        if (observation and maintenant <= limite + 2 and not _signal(dossier, courant).is_file()
                and ("signature" in courant or any(maintenant < s["fin"] for s in sessions))):
            try:
                garder, evenement = _transition(profil, zone, courant, observation, maintenant >= limite, maintenant)
            except _ERREURS:
                evenement = ("Interruption abandonnée", "Impossible de confirmer la commande du lecteur.", "erreur")
        if not garder:
            del etat["pieces"][zone]
    if evenement:
        # Un effet commun à plusieurs interactions ne doit pas être attribué à un seul Echo.
        sessions_alexa = [cle for cle, s in etat["sessions"].items() if not s["local"] and zone in s["zones"]]
        session = sessions_alexa[0] if len(sessions_alexa) == 1 else None
        with suivi_journal(profil, session=session):
            noter("Audio", *evenement, prive=zone)


def annuler(profil, zones, action):
    """Une commande explicite prime sur les droits de reprise de toutes les sessions."""
    if action not in _ACTIONS:
        return False
    try:
        dossier = dossier_pc()
        if not (dossier / _ETAT).is_file() or not _actif(dossier):
            return False
    except _ERREURS:
        return False
    try:
        with _modifier(profil, dossier) as etat:
            sorties = {z: etat["pieces"].pop(z) for z in zones if z in etat["pieces"]}
        if sorties:
            noter("Audio", "Reprise annulée", "Une commande explicite est prioritaire.", profil=profil)
        # Avant le remplacement d'une file, ne pas laisser le niveau temporaire
        # sur le nouveau morceau. Une commande de volume, elle, est prioritaire.
        for zone, suivi in sorties.items():
            if (suivi["mode"] != "attenuation" or "signature" not in suivi
                    or action in ("Volume", "Baisser", "Monter", "Muet", "Son")):
                continue
            try:
                service, lecteur, _, niveau, etape, _ = _observer(profil, zone, suivi)
                if etape == "playing" and niveau == suivi["attendu"] and suivi["reprise"]:
                    _ecrire(service, lecteur, suivi["original"])
                    noter("Audio", "Retour au volume initial envoyé", "Avant la commande explicite.", profil=profil)
            except _ERREURS:
                noter("Audio", "Volume initial non rétabli", "La lecture n’a pas pu être vérifiée.", "alerte", profil=profil)
        return bool(sorties)
    except _ERREURS:
        revoque = _revoquer(profil, dossier, zones)
        if revoque:
            noter("Audio", "Reprise annulée", "Commande prioritaire signalée au superviseur.", profil=profil)
        return revoque


def _pas(profil, dossier, interrompu=lambda: False, veille=None):
    with _modifier(profil, dossier) as etat:
        pieces = etat["pieces"].copy()
    for zone, suivi in pieces.items():
        if interrompu():
            return
        if veille is not None:
            limite = max((s["fin"] + s["delai"] for s in _zone_session(etat, zone)), default=0)
            stable = ("signature" in suivi and "confirmation" not in suivi
                      and (suivi["mode"] == "pause" or suivi["cible"] == suivi["attendu"]))
            if stable and time.monotonic() < min(limite, veille.get(zone, 0)):
                continue
            veille[zone] = time.monotonic() + 1
        _traiter(profil, dossier, zone, suivi, interrompu)
    with _modifier(profil, dossier) as etat:
        maintenant = time.monotonic()
        for identifiant, session in list(etat["sessions"].items()):
            if maintenant >= session["fin"] + session["delai"]:
                # Une autre conversation peut encore retenir une seule des
                # sorties. Les pièces déjà rendues doivent rester réutilisables.
                session["zones"] = [z for z in session["zones"] if z in etat["pieces"]]
            if not session["zones"]:
                del etat["sessions"][identifiant]


@contextmanager
def surveiller_interruptions(profil, arret):
    dossier = arret.parent
    etat = dossier / _ETAT
    termine = threading.Event()

    def interrompu():
        return termine.is_set() or arret.exists()

    def surveiller():
        veille = {}
        while not termine.wait(_INTERVALLE):
            if interrompu():
                break
            if etat.is_file():
                try:
                    _pas(profil.copy(), dossier, interrompu, veille)
                except _ERREURS:
                    continue

    with _verrou(dossier / _GARDE, 0) as libre:
        if not libre:
            raise ErreurPC("Un autre relais surveille déjà les interruptions.")
        etat.unlink(missing_ok=True)
        fil = threading.Thread(target=surveiller, daemon=True, name="StudioMaisonInterruptions")
        fil.start()
        try:
            yield
        finally:
            termine.set()
            fil.join(timeout=3)
            etat.unlink(missing_ok=True)
