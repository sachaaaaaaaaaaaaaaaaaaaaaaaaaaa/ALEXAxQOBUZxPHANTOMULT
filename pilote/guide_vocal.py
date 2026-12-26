"""Conversation pas à pas. Préparer une seule action, puis attendre un oui explicite."""
import re

from lambda_function import Refus
from lexique_pc import GUIDE
from modele_pieces import (_champs, _controle_libre, _lieux, _nombre_libre, _oral, _sans_accents,
                           _une_commande, decoder, zones_actives)
from pieces_pc import resume_pieces


_MEDIAS = {"Titre": "le titre", "Artiste": "l’artiste", "Album": "l’album", "Playlist": "la playlist"}
_ACTIONS = {
    "Pause": "mettre en pause", "Reprendre": "reprendre la musique",
    "Arreter": "arrêter la musique", "Suivant": "passer au titre suivant",
    "Precedent": "revenir au titre précédent", "Muet": "couper le son",
    "Son": "rétablir le son", "Monter": "monter le volume", "Baisser": "baisser le volume",
    "Info": "annoncer le titre en cours", "AnnulerMinuterie": "annuler la minuterie",
}
_MOTS = {
    "Pause": ("pause", "pose", "en pause", "mettre en pause", "mets en pause", "pause la musique"),
    "Reprendre": ("reprendre", "reprends", "reprend", "reprise", "continue", "reprends la musique"),
    "Arreter": ("arreter", "arreter la musique", "arrete la musique", "stop la musique", "arreter la lecture"),
    "Suivant": ("suivant", "suivante", "titre suivant", "la suivante", "chanson suivante"),
    "Precedent": ("precedent", "precedente", "titre precedent", "la precedente", "chanson precedente"),
    "Muet": ("couper le son", "coupe le son", "sourdine"),
    "Son": ("remets le son", "retablir le son", "enleve la sourdine", "remettre le son"),
    "Monter": ("plus fort", "monte le son", "monter le volume"),
    "Baisser": ("moins fort", "baisse le son", "baisser le volume"),
    "Info": ("information", "informations", "titre en cours", "quel est le titre", "quelle musique joue", "quel est le titre en cours",
             "qui chante", "c'est quoi cette chanson"),
    "Minuterie": ("minuterie", "minuteur", "arret differe"),
    "AnnulerMinuterie": ("annule la minuterie", "annuler la minuterie"),
}
_INTEGREES = {"AMAZON.YesIntent": "oui", "AMAZON.NoIntent": "non",
              "AMAZON.HelpIntent": "aide", "AMAZON.RepeatIntent": "repete"}
_OUI = ("oui", "oui c'est ca", "je confirme", "confirme")
_NON = ("non", "non merci", "non pas ca", "corriger", "je corrige")
_FIN = ("stop", "quitte", "annule", "annuler", "abandonne", "terminer", "arrete", "quitter")


def _normaliser(texte):
    texte = _sans_accents(texte.replace("’", "'"))
    texte = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", texte)
    texte = re.sub(r"\s*'\s*", "'", texte)
    texte = re.sub(r"^(?:(?:heu+|euh+|hum+)[, .…]+)+", "", texte)
    return " ".join(texte.strip(" .!?…").split())


_REPONSES = {_normaliser(phrase): nom for nom, phrases in GUIDE.items() for phrase in phrases}
_REPONSES.update({phrase: action for action, phrases in _MOTS.items() for phrase in phrases})


def _etape(phase, zone="", action="", valeur=""):
    return dict(phase=phase, zone=zone, action=action, valeur=valeur)


def commencer(profil):
    zones = zones_actives(profil)
    if not zones:
        raise Refus("Synchronisez d’abord les pièces avec Alexa dans Studio Maison.")
    if len(zones) == 1 and profil.get("piece_explicite") is not True:
        return _etape("action", zones[0])
    return _etape("piece")


def _plafond(profil, zone):
    for piece in resume_pieces(profil):
        if piece["zone"] == zone:
            return piece["plafond"]
    raise Refus("Vérifiez la pièce choisie.")


def _precedente(profil, etape):
    phase, zone, action = etape["phase"], etape["zone"], etape["action"]
    if phase == "action":
        return _etape("piece")
    if phase == "nom":
        return _etape("categorie", zone)
    if phase == "suite":
        return dict(etape, phase="confirmer")
    if phase == "confirmer":
        if action in _MEDIAS:
            return _etape("nom", zone, action)
        if action in ("Volume", "Minuterie"):
            return _etape("niveau" if action == "Volume" else "minutes", zone, action)
    if not zone:
        return commencer(profil)
    return _etape("action", zone)


def question(profil, etape):
    """Une seule question à la fois, sans énumérer toutes les pièces du foyer."""
    phase, zone = etape["phase"], etape["zone"]
    action, valeur = etape["action"], etape["valeur"]
    if phase.startswith("reprise_"):
        return "Vous aviez commencé une demande. Continuer le guide ? Dites oui ou non."
    if phase == "piece":
        zones = zones_actives(profil)
        choix = " ou ".join(zones[:2])
        return f"Dans quelle pièce ? Dites {choix}." if len(zones) <= 2 else f"Dans quelle pièce ? Par exemple, {choix}."
    if phase == "action":
        return f"{zone}. Que voulez-vous faire ? Dites écouter, pause, reprendre ou volume."
    if phase == "categorie":
        return "Que cherchez-vous ? Un titre, un artiste, un album ou une playlist ?"
    if phase == "nom":
        return {"Titre": "Quel est le nom de la chanson ?", "Artiste": "Quel artiste ?",
                "Album": "Quel est le nom de l’album ?", "Playlist": "Quel est le nom de la playlist ?"}[action] + \
               " Vous pouvez dire un seul mot."
    if phase == "suite":
        return "Quel mot voulez-vous ajouter ?"
    if phase == "niveau":
        return f"Quel volume ? Dites un nombre entre zéro et {_plafond(profil, zone)}."
    if phase == "minutes":
        return "Dans combien de minutes ? Dites un nombre entre un et cent quatre-vingts."
    if phase == "confirmer":
        if action in _MEDIAS:
            return (f"{zone}. Écouter {_MEDIAS[action]} {valeur} ? "
                    "Dites oui, non, ou suite pour ajouter un mot.")
        objet = _ACTIONS.get(action)
        if action == "Volume":
            objet = f"régler le volume à {valeur} pour cent"
        elif action == "Minuterie":
            objet = f"arrêter la musique dans {valeur} minute" + ("s" if valeur != "1" else "")
        if objet:
            return f"{zone}. Voulez-vous {objet} ? Dites oui ou non."
    raise Refus("Rouvrez Studio Maison et dites guide-moi.")


def mot_guide(intention):
    """Reconnaître aussi les mots du guide dans le champ libre du dialogue normal."""
    nom = intention.get("name")
    if nom == "MusiqueIci":
        texte = _normaliser(_champs(intention, {"recherche"})["recherche"])
        if texte in _OUI + _NON:
            return "confirmation"
        return _REPONSES.get(texte, "")
    if nom in _INTEGREES:
        return "confirmation" if nom in ("AMAZON.YesIntent", "AMAZON.NoIntent") else ""
    if isinstance(nom, str) and nom.endswith("Ici") and nom[:-3] in GUIDE:
        _champs(intention, set())
        return nom[:-3]
    return ""


def _analyser(intention, zones):
    """Alexa peut envoyer une intention normale ou la réponse dans SearchQuery."""
    nom = intention.get("name")
    if nom == "MusiqueIci":
        texte = _champs(intention, {"recherche"})["recherche"]
        return _normaliser(texte), texte, None
    if nom in _INTEGREES:
        _champs(intention, set())
        return _INTEGREES[nom], "", None
    if not isinstance(nom, str) or nom.startswith(("AMAZON.", "Raccourci")):
        return "", "", None
    ordre = decoder(intention, zones)
    action = ordre["action"]
    if action in GUIDE:
        return _normaliser(GUIDE[action][0]), "", None
    return "", "", ordre


def _lieu(mot, zones):
    return next((zone for zone in zones if mot in {
        _normaliser(_oral(zone)), _normaliser(zone),
        *(_normaliser(lieu) for lieu, _ in _lieux(zone)),
        *(_normaliser(article + _oral(zone)) for article in ("le ", "la ", "l'"))
    }), None)


def _choisir(profil, zone, action, valeur=""):
    if action == "GuideEcouter":
        return _etape("categorie", zone)
    if action in ("GuideVolume", "Volume", "Minuterie"):
        operation = "Minuterie" if action == "Minuterie" else "Volume"
        if not valeur:
            return _etape("minutes" if operation == "Minuterie" else "niveau", zone, operation)
        return _chiffre(profil, zone, operation, valeur)
    if action.startswith("Guide"):
        action = action[5:]
    if action in _MEDIAS:
        return _etape("confirmer" if valeur else "nom", zone, action, valeur)
    if action in _ACTIONS:
        return _etape("confirmer", zone, action)
    raise Refus("Je n’ai pas compris l’action.")


def _chiffre(profil, zone, action, texte):
    volume = action == "Volume"
    unite = r"(?: *%| pour ?cents?)$" if volume else r" minutes?$"
    valeur = int(_nombre_libre(re.sub(unite, "", texte)))
    if not (0 <= valeur <= _plafond(profil, zone) if volume else 1 <= valeur <= 180):
        raise Refus("Ce nombre est hors des limites.")
    return _etape("confirmer", zone, action, str(valeur))


def avancer(profil, etape, intention):
    """Retourner (étape, préambule). Seul un oui à l’étape confirmer fournit un ordre."""
    zones = zones_actives(profil)
    phase, zone = etape["phase"], etape["zone"]
    action, valeur = etape["action"], etape["valeur"]
    if (zone and zone not in zones) or not zones:
        raise Refus("La pièce n’est plus disponible.")
    try:
        mot, texte, ordre = _analyser(intention, zones)
    except Refus:
        return etape, "Je n’ai pas compris."
    choix = _REPONSES.get(mot, "")
    if phase in ("action", "categorie") and mot in ("l'artiste", "l'album", "la playlist", "la chanson"):
        choix = {"l'artiste": "GuideArtiste", "l'album": "GuideAlbum",
                 "la playlist": "GuidePlaylist", "la chanson": "GuideTitre"}[mot]
    if mot in _FIN:
        return _etape("fin"), "D’accord, j’arrête le guide."
    if choix == "GuideAttendre":
        return _etape("attendre"), ""
    if choix in ("Guide", "GuideRecommencer"):
        return commencer(profil), "Reprenons."
    if mot in ("repete", "repeter", "redis", "pardon", "encore une fois"):
        return etape, ""
    if mot in ("aide", "aide moi"):
        aide = ("Vous pouvez aussi dire suivant, précédent, coupe le son ou arrête la musique."
                if phase == "action" else "Dites répète pour réécouter, retour pour revenir ou stop pour quitter.")
        return etape, aide
    if phase.startswith("reprise_"):
        if mot in _OUI:
            return dict(etape, phase=phase.removeprefix("reprise_")), ""
        if mot in _NON or choix == "GuideRetour":
            return _etape("fin"), "D’accord, j’ai oublié la demande."
        return etape, ""
    if choix == "GuideRetour" or mot in _NON:
        return _precedente(profil, etape), ""
    if phase == "confirmer":
        if mot in _OUI:
            if action not in (*_ACTIONS, *_MEDIAS, "Volume", "Minuterie") or zone not in zones:
                raise Refus("Recommencez la demande.")
            if action in ("Volume", "Minuterie"):
                _chiffre(profil, zone, action, valeur)
            if action in _MEDIAS and not 0 < len(valeur) <= 120:
                raise Refus("Vérifiez le nom.")
            return dict(action=action, zone=zone, valeur=valeur, destination=None), ""
        if choix == "GuideSuite" and action in _MEDIAS:
            return dict(etape, phase="suite"), ""
        return etape, "Je n’ai rien changé."
    if mot in _OUI or (mot in ("", "euh", "heu", "merci", "d'accord") and ordre is None):
        return etape, ""
    if phase == "piece":
        lieu = ordre.get("zone") if ordre and ordre["action"] == "Choisir" else _lieu(mot, zones)
        if lieu in zones:
            return _etape("action", lieu), ""
        return etape, "Dites seulement la pièce."
    if choix == "GuideSuite":
        return etape, ""
    if ordre and ordre["zone"] not in (None, zone):
        return etape, "Pour changer de pièce, dites recommence."
    if phase in ("action", "categorie"):
        demande = ordre["action"] if ordre else choix
        if demande == "Choisir":
            return _etape("action", zone), ""
        if not demande and texte:
            from modele_pieces import suite_musicale
            try:
                resultat = suite_musicale(intention, zones)
                if resultat["zone"] in (None, zone) and resultat["action"] in _ACTIONS:
                    demande = resultat["action"]
            except Refus:
                pass
        try:
            return _choisir(profil, zone, demande, ordre["valeur"] if ordre else ""), ""
        except Refus:
            return etape, "Je n’ai pas compris."
    if phase in ("niveau", "minutes"):
        if ordre and ordre["action"] == action:
            mot = ordre["valeur"]
        try:
            return _chiffre(profil, zone, action, mot), ""
        except Refus:
            return etape, "Essayez encore."
    if phase in ("nom", "suite"):
        if ordre and ordre["action"] == action:
            texte = ordre["valeur"]
        if not texte or choix or _lieu(mot, zones) or re.match(r"^(?:je ne |je sais pas|je cherche|ne |pas |non |annule |arrete )", mot):
            return etape, "Dites seulement le nom."
        complet = " ".join(filter(None, (valeur, texte))) if phase == "suite" else texte
        try:
            if _controle_libre(mot, zones):
                return etape, "Pour changer d’action, dites recommence."
            _une_commande(complet, zones)
        except Refus:
            return etape, "Dites seulement le nom."
        if len(complet) > 120 or any(c in complet for c in "/\\:") or complet.startswith("."):
            return etape, "Ce nom n’est pas utilisable."
        return _etape("confirmer", zone, action, complet), ""
    return etape, "Je n’ai pas compris."
