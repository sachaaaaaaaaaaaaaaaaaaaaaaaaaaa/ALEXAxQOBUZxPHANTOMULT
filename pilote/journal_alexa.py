"""Projection des événements vocaux. Jamais d’enveloppe Alexa ni de sortie brute du relais."""
import re
import time

from journal_pc import noter, suivi

_RELAIS = {
    "RECU": ("Demande signée reçue", "Signature et horodatage vérifiés.", "info"),
    "DOUBLON": ("Doublon", "Réponse réutilisée sans répéter la commande.", "alerte"),
    "CONFLIT": ("Demande incohérente", "Même référence, contenu différent. HTTP 400.", "erreur"),
    "OCCUPE": ("Relais occupé", "La commande précédente est toujours en cours. HTTP 503.", "alerte"),
    "SATURE": ("File saturée", "Trop de demandes rapprochées. HTTP 503.", "erreur"),
    "EXPIRE": ("Demande expirée", "Horodatage hors délai. HTTP 400.", "alerte"),
    "ATTENTE": ("Avis d’attente prêt", "Demande de lecture envoyée. Patientez, je n’ai pas encore la confirmation.", "alerte"),
    "REPONSE": ("Réponse prête", "Le pilote a remis sa réponse au relais local.", "info"),
    "HTTP": ("Écriture HTTP terminée", "Réponse écrite par le relais local. Réception par Amazon à confirmer.", "ok"),
    "HTTPREFUS": ("Écriture HTTP terminée", "Le relais local a refusé la demande.", "alerte"),
    "HTTPBUSY": ("Écriture HTTP terminée", "Le relais local a signalé son indisponibilité.", "alerte"),
    "COUPURE": ("Connexion HTTP interrompue", "Écriture incomplète. Vérifiez le lecteur avant de répéter.", "erreur"),
    "DELAI": ("Délai du pilote dépassé", "Vérifiez l’état du lecteur avant de répéter.", "erreur"),
    "ECHEC": ("Échec du pilote", "Réponse absente ou invalide.", "erreur"),
    "SECOURS": ("Réponse de secours prête", "Pas de confirmation du PC. Vérifiez le lecteur avant de répéter.", "alerte"),
}
_DEMANDES = {"LaunchRequest": "Ouverture de la skill", "IntentRequest": "Demande Alexa",
             "SessionEndedRequest": "Fin de session"}
_RAISONS = {"USER_INITIATED": "Fin demandée par l’utilisateur", "ERROR": "Erreur signalée par Alexa",
            "EXCEEDED_MAX_REPROMPTS": "Aucune réponse après la relance"}


def evenement_relais(ligne, profil):
    # Ce signal privé ne devient jamais une ligne du journal. Le superviseur
    # contrôle à nouveau le foyer et la session avant de borner l'interruption.
    fin = re.fullmatch(r"STUDIO_FIN ([a-f0-9]{64}) ([a-f0-9]{64})\n?", ligne)
    if fin:
        if not profil.get("alexa_desactivee") and fin[1] == profil.get("compte"):
            from interruption_pc import terminer
            terminer(profil, fin[2])
        return
    trace = re.fullmatch(r"STUDIO_EVT ([a-f0-9]{12}) ([A-Z]{1,12}) ([0-9]{1,6})\n?", ligne)
    if trace and trace[2] in _RELAIS:
        with suivi(profil, tour=trace[1]):
            code = {"HTTP": 200, "HTTPREFUS": 400, "HTTPBUSY": 503}.get(trace[2])
            noter("Relais", *_RELAIS[trace[2]], duree_ms=int(trace[3]), code=code)


def _demande(demande):
    genre = demande.get("type")
    intention = demande.get("intent") or {}
    nom = intention.get("name", "")
    if not isinstance(nom, str) or not re.fullmatch(r"[a-zA-Z0-9_.]{1,128}", nom):
        nom = ""
    if nom.startswith("Raccourci"):
        nom = "Raccourci"
    nom = re.sub("Piece[a-p]{20}$", "Piece", nom)
    slots = intention.get("slots") or {}
    champs = []
    for cle in ("zone", "destination", "recherche", "niveau", "minutes"):
        valeur = (slots.get(cle) or {}).get("value")
        if isinstance(valeur, str):
            champs.append((cle, valeur))
    detail = nom or _RAISONS.get(demande.get("raison"), "")
    if champs:
        detail += " · " + ", ".join(k for k, _ in champs)
    noter("Alexa", _DEMANDES.get(genre, "Demande inconnue"), detail,
          "erreur" if demande.get("raison") == "ERROR" else "info",
          prive=" · ".join(f"{k} = {v}" for k, v in champs))


def _reponse(resultat, debut):
    reponse = resultat["response"]
    if not reponse:
        return
    texte = reponse.get("outputSpeech", {}).get("text", "")
    rappel = reponse.get("reprompt", {}).get("outputSpeech", {}).get("text", "")
    question = any(d.get("type") == "Dialog.ElicitSlot" for d in reponse.get("directives", []))
    detail = "Fin du dialogue" if reponse.get("shouldEndSession") else "Session ouverte"
    if question:
        detail += " · Dialog.ElicitSlot · recherche"
    if rappel:
        texte += " · Relance — " + rappel
    noter("Dialogue", "Question préparée" if question else "Réponse préparée", detail,
          prive=texte, duree_ms=(time.perf_counter_ns() - debut) // 1_000_000)


def traiter_avec_journal(profil, demande, traiter, signaler):
    """Le texte produit par le pilote peut différer du message envoyé si l’API tarde."""
    session = demande.get("session")
    with suivi(profil, session=session, tour=demande.get("trace")):
        debut = time.perf_counter_ns()
        try:
            _demande(demande)
        except (TypeError, AttributeError, KeyError, ValueError):
            noter("Alexa", "Paramètres non reconnus", niveau="alerte")
        resultat = traiter(profil, demande, signaler)
        try:
            _reponse(resultat, debut)
        except (TypeError, AttributeError, KeyError, ValueError):
            noter("Dialogue", "Format de réponse inattendu", niveau="alerte")
        return resultat
