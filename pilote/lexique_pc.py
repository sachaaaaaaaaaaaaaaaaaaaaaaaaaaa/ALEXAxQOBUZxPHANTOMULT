"""Vocabulaire de la skill Windows, sans modifier le modèle historique Lambda.

Les demandes de musique utilisent un seul champ libre par exemple. Les commandes
de transport et de volume partagent un vocabulaire fermé des pièces du foyer.
"""

RECHERCHES = {
    "Titre": ("le titre", "la chanson", "le morceau"),
    "Artiste": ("l'artiste", "de la musique de", "du", "de"),
    "Album": ("l'album",),
    "Playlist": ("la playlist", "ma playlist", "la liste de lecture", "la play list"),
    "Musique": ("",),
    "Ajouter": ("le titre", "la chanson", "le morceau"),
}

# Mots isolés pour entrer dans le guide et répondre à une question après
# ouverture de la skill. Ils ne constituent jamais à eux seuls un ordre audio.
GUIDE = {
    "Guide": ("guide-moi", "guide moi", "guide", "mode guidé", "pas à pas",
              "aide-moi pas à pas", "je veux être guidé", "ouvre le guide"),
    "GuideEcouter": ("écouter", "écoute", "écouter de la musique", "je veux écouter", "musique"),
    "GuideTitre": ("titre", "un titre", "le titre", "chanson", "une chanson", "un morceau"),
    "GuideArtiste": ("artiste", "un artiste", "une artiste", "chanteur", "chanteuse"),
    "GuideAlbum": ("album", "un album"),
    "GuidePlaylist": ("playlist", "une playlist", "liste de lecture", "une liste de lecture"),
    "GuideVolume": ("volume", "le volume", "régler le volume", "changer le volume"),
    "GuideRetour": ("retour", "revenir", "reviens", "étape précédente"),
    "GuideRecommencer": ("recommence", "recommencer", "au début", "depuis le début"),
    "GuideSuite": ("suite", "la suite", "ajouter un mot", "un autre mot"),
    "GuideAttendre": ("attends", "attendez", "un instant", "laisse-moi du temps"),
}

# {lieu} devient par exemple « au salon » ou « sur la terrasse ».
# {origine} devient « du salon » ou « de la terrasse ».
COMMANDES = {
    "Pause": (
        "pause {lieu}", "mets en pause {lieu}", "mettre en pause {lieu}",
        "mets la musique en pause {lieu}", "mettre la musique en pause {lieu}",
        "peux-tu mettre la musique {origine} en pause", "fais une pause {lieu}",
        "mets la musique {origine} en pause",
        "mets pause {lieu}", "mets sur pause {lieu}",
        "mets le son en pause {lieu}", "mets la musique sur pause {lieu}",
        "je veux mettre en pause {lieu}",
        "pause la musique {lieu}", "mettre sur pause {lieu}",
        "mets la lecture en pause {lieu}", "pause la lecture {lieu}",
        "pose {lieu}", "mets en pose {lieu}", "pose la musique {lieu}",
        "mets sur pose {lieu}", "peux-tu mettre sur pause {lieu}",
        "mets la zik en pause {lieu}", "mais la musique en pause {lieu}",
        "mais en pause {lieu}",
    ),
    "Arreter": (
        "arrête la musique {lieu}", "arrêter la musique {lieu}", "stop {lieu}",
        "arrête la lecture {lieu}", "arrêter la lecture {lieu}", "stoppe la musique {lieu}",
        "coupe la musique {lieu}", "couper la musique {lieu}", "arrête {lieu}",
        "stoppe la lecture {lieu}", "arrête la musique {origine}",
        "stop la musique {lieu}", "ne joue plus {lieu}",
        "arrête le morceau {lieu}",
        "arrête la zik {lieu}", "arrête-moi la musique {lieu}",
    ),
    "Reprendre": (
        "reprends la musique {lieu}", "reprendre la musique {lieu}",
        "reprends la lecture {lieu}", "reprendre la lecture {lieu}", "reprends {lieu}",
        "reprendre {lieu}", "continue la lecture {lieu}", "relance la musique {lieu}",
        "continue la musique {lieu}", "reprends {lieu} s'il te plaît", "reprends la musique {origine}",
        "allume la musique {lieu}", "redémarre la musique {lieu}",
        "reprend la musique {lieu}", "reprend la lecture {lieu}",
        "remets la musique {lieu}", "continue {lieu}",
        "relance la lecture {lieu}",
        "remet la musique {lieu}", "on reprend {lieu}",
        "reprend {lieu}", "remet la lecture {lieu}",
        "remets la lecture {lieu}",
        "tu peux relancer la musique {lieu}", "reprend le son {lieu}",
        "continue le morceau {lieu}", "continue s'il te plaît {lieu}",
    ),
    "Suivant": (
        "passe au titre suivant {lieu}", "passer au titre suivant {lieu}",
        "passer à la chanson suivante {lieu}", "passe à la chanson suivante {lieu}",
        "titre suivant {lieu}", "piste suivante {lieu}", "morceau suivant {lieu}",
        "chanson suivante {lieu}", "passe au morceau suivant {lieu}", "suivant {lieu}",
        "suivante {lieu}", "passe à la suivante {lieu}",
        "mets la chanson suivante {lieu}",
        "passe la chanson {lieu}", "la suivante {lieu}",
        "suivant s'il te plaît {lieu}", "passe à la prochaine {lieu}",
        "morceau d'après {lieu}", "mets le morceau suivant {lieu}",
        "mets la suivante {lieu}", "sauter le titre {lieu}",
        "passe à la piste suivante {lieu}",
    ),
    "Precedent": (
        "passe au titre précédent {lieu}", "passer au titre précédent {lieu}",
        "passer à la chanson précédente {lieu}", "passe à la chanson précédente {lieu}",
        "titre précédent {lieu}", "piste précédente {lieu}", "morceau précédent {lieu}",
        "chanson précédente {lieu}", "passe au morceau précédent {lieu}",
        "reviens au titre précédent {lieu}", "précédent {lieu}",
        "précédente {lieu}", "passe à la précédente {lieu}",
        "mets la chanson précédente {lieu}",
        "la précédente {lieu}", "retourne à la précédente {lieu}",
        "reviens en arrière {lieu}", "mets la précédente {lieu}",
        "reviens à la chanson d'avant {lieu}", "piste d'avant {lieu}",
        "passe au précédent {lieu}",
    ),
    "Volume": (
        "règle le volume {origine} à {niveau} pour cent", "règle le volume {origine} à {niveau}",
        "régler le volume {origine} à {niveau} pour cent", "régler le volume {origine} à {niveau}",
        "mets le volume {origine} à {niveau} pour cent", "mets le volume {origine} à {niveau}",
        "mettre le volume {origine} à {niveau} pour cent", "mettre le volume {origine} à {niveau}",
        "volume {origine} à {niveau} pour cent", "mets le son {origine} à {niveau} pour cent",
        "mets le volume à {niveau} pour cent {lieu}", "volume à {niveau} {lieu}",
        "mets le son à {niveau} pour cent {lieu}", "mets le son à {niveau} {lieu}",
        "mets le volume à {niveau} {lieu}", "volume {niveau} {lieu}",
        "met le volume à {niveau} {lieu}", "mais le volume à {niveau} pour cent {lieu}",
        "mais le volume à {niveau} pourcent {lieu}",
        "règle le son à {niveau} {lieu}", "passe le volume à {niveau} {lieu}",
        "volume {niveau} pour cent {lieu}", "tu peux mettre le volume à {niveau} pour cent {lieu}",
        "mets le son à {niveau} pourcents {lieu}", "mets le son {origine} à {niveau}",
    ),
    "Monter": (
        "monte le volume {origine}", "monter le volume {origine}", "augmente le volume {origine}",
        "augmenter le volume {origine}", "monte le son {lieu}", "monter le son {lieu}",
        "plus fort {lieu}", "augmente le son {lieu}", "monte le volume {lieu}",
        "un peu plus fort {lieu}", "mets plus fort {lieu}",
        "monte un peu le son {lieu}",
        "mets un peu plus fort {lieu}", "monte d'un cran {lieu}",
        "un cran plus fort {lieu}", "augmente un peu le son {lieu}",
        "encore plus fort {lieu}", "met plus fort {lieu}",
    ),
    "Baisser": (
        "baisse le volume {origine}", "baisser le volume {origine}", "diminue le volume {origine}",
        "diminuer le volume {origine}", "baisse le son {lieu}", "baisser le son {lieu}",
        "moins fort {lieu}", "diminue le son {lieu}", "baisse le volume {lieu}",
        "un peu moins fort {lieu}", "mets moins fort {lieu}",
        "baisse un peu le son {lieu}",
        "mets un peu moins fort {lieu}", "baisse d'un cran {lieu}",
        "un cran moins fort {lieu}", "diminue un peu le volume {lieu}",
        "encore moins fort {lieu}", "met moins fort {lieu}",
    ),
    "Muet": (
        "coupe le son {lieu}", "couper le son {lieu}", "mets en sourdine {lieu}",
        "coupe le son {origine}", "mets le son {origine} en sourdine", "sourdine {lieu}",
        "active le mode silencieux {lieu}", "active la sourdine {lieu}",
        "arrête le son {lieu}", "coupe le volume {lieu}",
        "coupes le son {lieu}", "mets en mode silencieux {lieu}",
        "mode silencieux {lieu}", "arrête le son du lecteur {lieu}",
        "met le son en sourdine {lieu}", "stoppe le son {lieu}",
    ),
    "Son": (
        "remets le son {lieu}", "rétablis le son {lieu}", "remets le son {origine}",
        "désactive la sourdine {lieu}", "réactive le son {lieu}",
        "désactive le mode silencieux {lieu}",
        "enlève la sourdine {lieu}", "enlever la sourdine {lieu}",
        "rallume le son {lieu}", "remet le son {lieu}", "retire la sourdine {lieu}",
        "réactive le volume {lieu}", "remets le volume {lieu}",
        "retire le mode silencieux {lieu}", "enlève le mode silencieux {lieu}",
    ),
    "Aleatoire": (
        "active la lecture aléatoire {lieu}", "active le mode aléatoire {lieu}",
        "mélange la file {lieu}", "lecture aléatoire {lieu}",
        "mets le mode aléatoire {lieu}", "mets en aléatoire {lieu}",
        "mets la lecture en aléatoire {lieu}", "active le mélange {lieu}",
    ),
    "Ordre": (
        "désactive la lecture aléatoire {lieu}", "désactive le mode aléatoire {lieu}",
        "remets la lecture dans l'ordre {lieu}", "arrête la lecture aléatoire {lieu}",
        "enlève le mode aléatoire {lieu}", "désactive l'aléatoire {lieu}",
    ),
    "RepeterTitre": (
        "répète ce titre {lieu}", "répète le titre {lieu}", "répète cette chanson {lieu}",
        "joue ce morceau en boucle {lieu}", "répète ce morceau {lieu}",
        "répète la chanson {lieu}", "mets le morceau en boucle {lieu}",
        "remets ce titre en boucle {lieu}",
    ),
    "RepeterFile": (
        "répète la file {lieu}", "répète la liste de lecture {lieu}", "répète la playlist {lieu}",
        "répète l'album {lieu}", "répète tout {lieu}", "lecture en boucle {lieu}",
        "joue en boucle {lieu}",
    ),
    "FinRepetition": (
        "arrête la répétition {lieu}", "désactive la répétition {lieu}", "ne répète plus {lieu}",
        "arrête la lecture en boucle {lieu}",
        "arrête de répéter {lieu}", "enlève le mode répétition {lieu}",
    ),
    "Info": (
        "quel est le titre en cours {lieu}", "quel est ce morceau {lieu}", "quel est ce titre {lieu}",
        "qui chante cette chanson {lieu}", "qui chante {lieu}", "qu'est-ce qui joue {lieu}",
        "quel morceau est en cours {lieu}", "quelle chanson passe {lieu}",
        "quelle musique joue {lieu}", "qu'est-ce que j'écoute {lieu}",
        "quel est le titre {lieu}", "quel titre passe {lieu}",
        "quelle est cette chanson {lieu}", "c'est quoi cette musique {lieu}",
        "c'est quoi cette chanson {lieu}", "quel morceau est en train de jouer {lieu}",
        "qu'est-ce qu'on écoute {lieu}", "qui est l'artiste {lieu}",
        "tu peux me dire le nom de la chanson {lieu}", "quel morceau passe {lieu}",
        "dis-moi ce qui joue {lieu}", "qui c'est qui chante {lieu}",
    ),
    "Favori": (
        "ajoute ce titre aux favoris {lieu}", "ajoute ce titre à mes favoris {lieu}",
        "ajoute cette chanson aux favoris {lieu}", "ajoute le morceau {origine} à mes favoris",
    ),
    "Minuterie": (
        "arrête la musique dans {minutes} minutes {lieu}", "arrête la musique {lieu} dans {minutes} minutes",
        "arrête la musique {lieu} dans {minutes} minute", "programme un arrêt dans {minutes} minutes {lieu}",
        "minuterie de {minutes} minutes {lieu}", "coupe la musique dans {minutes} minutes {lieu}",
        "mets une minuterie de {minutes} minutes {lieu}", "mets un minuteur de {minutes} minutes {lieu}",
        "arrête dans {minutes} minutes {lieu}", "arrête dans {minutes} minute {lieu}",
        "arrête la lecture dans {minutes} minutes {lieu}", "coupe dans {minutes} minutes {lieu}",
        "mets un timer de {minutes} minutes {lieu}", "mets une minuterie pour {minutes} minutes {lieu}",
        "dans {minutes} minutes arrête la musique {lieu}", "éteins la musique dans {minutes} minutes {lieu}",
    ),
    "AnnulerMinuterie": (
        "annule la minuterie {lieu}", "annule la minuterie {origine}", "annule l'arrêt programmé {lieu}",
        "supprime la minuterie {lieu}",
        "annule le minuteur {lieu}",
        "annule le timer {lieu}", "annule l'arrêt {lieu}",
        "enlève la minuterie {lieu}",
    ),
}


# Amazon ne transmet pas la phrase d'origine avec les intentions de contrôle.
# Apprendre à demander une précision plutôt qu'exécuter l'action inversée.
A_PRECISER = (
    "ne mets pas la musique", "ne mets rien", "je ne veux pas de musique", "pas de musique",
    "ne lance rien", "ne lance pas la musique", "ne coupe pas le son", "ne coupe pas la musique",
    "ne monte pas le son", "ne monte pas le volume", "ne baisse pas le son", "ne baisse pas le volume",
    "ne mets pas en pause", "ne mets pas la musique en pause", "ne reprends pas la musique",
    "n'arrête pas la musique", "arrête de monter le volume", "arrête de baisser le volume",
    "arrête non reprends", "pause non je veux dire reprise", "reprends puis mets en pause",
    "reprends la musique puis mets en pause", "pause et reprends", "pause puis reprends",
    "mets en pause et coupe le son", "mets la musique en pause et coupe le son",
    "baisse le volume et mets en pause", "passe le titre et baisse le son",
    "passe au titre suivant puis mets en pause", "arrête la musique dans cinq secondes",
    "fais une pause de cinq minutes", "mets du son", "mets de la musique",
    "arrête la musique dans dix secondes", "arrête la musique dans trente secondes",
    "je ne veux pas couper le son", "je ne veux pas arrêter la musique",
)


def recherches(action, lieu):
    """Garder la requête libre en fin d’exemple, avec une amorce verbale."""
    if action == "Ajouter":
        for verbe in ("ajoute", "ajouter", "mets dans la file", "ajoute à la file"):
            for objet in RECHERCHES[action]:
                yield f"{verbe} {lieu} {objet} {{recherche}}"
        return
    for verbe in ("joue", "mets", "lance", "jouer", "mettre", "lancer"):
        for objet in RECHERCHES[action]:
            if objet in ("du", "de") and verbe not in ("mets", "joue"):
                continue
            yield f"{verbe} {lieu} {objet} {{recherche}}"
    if action == "Musique":
        for verbe in ("je veux écouter", "je voudrais écouter", "peux-tu jouer", "peux-tu mettre", "fais-moi écouter", "écoute"):
            yield f"{verbe} {lieu} {{recherche}}"
        if not lieu:
            for verbe in ("met", "mais", "j'aimerais écouter", "tu peux jouer", "fais jouer",
                          "peux-tu lancer", "mets-moi", "mets moi", "euh joue"):
                yield f"{verbe} {{recherche}}"
    if action == "Artiste":
        if not lieu:
            yield "du {recherche}"
        yield f"je voudrais écouter {lieu} l'artiste {{recherche}}"


def variantes(action, lieu, origine):
    for phrase in COMMANDES[action]:
        # Sans lieu, « stop » est réservé au dialogue Alexa. Pour couper la
        # lecture, il faut une vraie demande d’arrêt de musique.
        texte = phrase.replace("{lieu}", lieu).replace("{origine}", origine)
        if texte.strip() not in ("stop", "arrête"):
            yield texte
