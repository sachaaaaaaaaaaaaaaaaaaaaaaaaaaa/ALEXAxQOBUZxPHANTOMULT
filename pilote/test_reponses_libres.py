"""Réponses libres après une question d’Alexa, sans réseau ni foyer réel."""
import unittest

from lambda_function import Refus
from modele_pieces import suite_musicale
from raccourcis_pc import valider_raccourcis
from test_testeur_vocal import foyer


def repondre(phrase):
    demande = {"name": "MusiqueIci", "slots": {"recherche": {"value": phrase}}}
    return suite_musicale(demande, ["Salon", "Cuisine", "Entrée", "Chambre 2"], piece="Salon")


class ReponsesLibres(unittest.TestCase):
    def test_controles_et_formules_de_politesse(self):
        for phrase, action, zone in (
            ("reprend la musique", "Reprendre", None),
            ("continue", "Reprendre", None),
            ("continue dans la cuisine", "Reprendre", "Cuisine"),
            ("s’il te plaît baisse le son", "Baisser", None),
            ("S'il te plait, baisse le son dans l’entrée", "Baisser", "Entrée"),
            ("un peu moins fort au salon", "Baisser", "Salon"),
            ("un peu moins fort dans la chambre 2", "Baisser", "Chambre 2"),
            ("un peu plus fort dans la cuisine", "Monter", "Cuisine"),
            ("peux-tu baisser le volume au salon", "Baisser", "Salon"),
            ("baisse un peu le son", "Baisser", None),
            ("je veux mettre en pause", "Pause", None),
            ("mets sur pause", "Pause", None),
            ("sur pause", "Pause", None),
            ("en pause", "Pause", None),
            ("en sourdine", "Muet", None),
            ("mets la musique sur pause dans la cuisine", "Pause", "Cuisine"),
            ("peux-tu mettre la musique de la cuisine en pause", "Pause", "Cuisine"),
            ("peux tu mettre la musique du salon en pause", "Pause", "Salon"),
            ("joue en boucle", "RepeterFile", None),
            ("mets le mode aléatoire", "Aleatoire", None),
            ("le mode aléatoire", "Aleatoire", None),
            ("ne joue plus", "Arreter", None),
            ("la suivante", "Suivant", None),
            ("retourne à la précédente", "Precedent", None),
            ("c’est quoi cette chanson ?", "Info", None),
            ("quel morceau est en train de jouer", "Info", None),
            ("c'est quoi cette chanson au salon", "Info", "Salon"),
            ("annule le minuteur", "AnnulerMinuterie", None),
        ):
            with self.subTest(phrase=phrase):
                self.assertEqual(repondre(phrase), dict(action=action, zone=zone, valeur="", destination=None))

    def test_volume_dicte_conserve_sa_valeur(self):
        for phrase, valeur, zone in (
            ("mets le son à quatre", "4", None),
            ("le son à trois", "3", None),
            ("volume quatre", "4", None),
            ("volume à quatre", "4", None),
            ("mets le son à trois pour cent au salon", "3", "Salon"),
            ("mets le son à quatre au salon", "4", "Salon"),
            ("mets le volume à 5 pour cent au salon", "5", "Salon"),
            ("mets le son à 3 pour cent dans la cuisine", "3", "Cuisine"),
            ("mets le son de la cuisine à zéro", "0", "Cuisine"),
            ("mets le son à quatre-vingt-dix-neuf", "99", None),
        ):
            with self.subTest(phrase=phrase):
                self.assertEqual(repondre(phrase), dict(action="Volume", zone=zone, valeur=valeur, destination=None))

    def test_changer_uniquement_la_piece(self):
        for phrase, zone in (
            ("non la cuisine", "Cuisine"),
            ("non, plutôt dans la cuisine", "Cuisine"),
            ("plutôt la cuisine", "Cuisine"),
            ("plutot l'entree", "Entrée"),
            ("non, chambre deux", "Chambre 2"),
            ("plutôt la chambre 2", "Chambre 2"),
        ):
            with self.subTest(phrase=phrase):
                self.assertEqual(repondre(phrase), dict(action="Choisir", zone=zone, valeur="", destination=None))

    def test_pas_de_recherche_par_defaut_sur_une_reponse_negative_ou_sociale(self):
        for phrase in ("merci", "non merci", "d’accord", "OK", "merci beaucoup", "merci bien", "c’est bon",
                       "ne mets rien", "laisse tomber"):
            with self.subTest(phrase=phrase):
                self.assertEqual(repondre(phrase)["action"], "AnnulerChoix")

    def test_raccourci_existant_prioritaire_sur_la_politesse(self):
        profil = foyer(["Salon"])
        profil["modele_alexa"]["version"] = "1.4"
        raccourci = dict(phrase="merci bien", action="Pause", zone="Salon", valeur="")
        actifs = valider_raccourcis(profil, [raccourci])
        profil.update(raccourcis=actifs, raccourcis_alexa=actifs)
        demande = {"name": "MusiqueIci", "slots": {"recherche": {"value": "merci bien"}}}
        self.assertEqual(suite_musicale(demande, ["Salon"], profil=profil, piece="Salon")["action"], "Pause")

    def test_deux_pieces_reconnues_par_le_meme_article(self):
        demande = {"name": "MusiqueIci", "slots": {"recherche": {"value": "non le salon"}}}
        with self.assertRaises(Refus):
            suite_musicale(demande, ["Salon", "Le salon"])

    def test_ne_jamais_transformer_un_ordre_incomplet_en_titre(self):
        for phrase in (
            "non la cave", "plutôt le jardin", "non la cuisine et le salon", "plutôt",
            "reprend la musique de la cave", "c’est quoi cette chanson dans la cave",
            "un peu moins fort partout", "continue dans la cave", "mets le mode aléatoire ailleurs",
            "ne joue plus dans la cave", "mets sur pause dans la cave", "mets le son à quatre ou cinq",
            "mets le son à moins trois", "volume à -2", "arrête la musique dans un moment",
            "annule le minuteur de la cave", "passe à la suivante dans la cuisine et au salon",
            "mets une minuterie de cinq secondes", "mets le son à quatre pour cent au garage",
            "quelle est cette chanson ailleurs", "qu'est-ce qui joue chez moi", "quel titre passe ailleurs",
            "mets la chanson suivante ailleurs",
        ):
            with self.subTest(phrase=phrase), self.assertRaises(Refus):
                repondre(phrase)

    def test_les_titres_explicites_restent_des_titres(self):
        for titre in ("Merci", "D’accord", "La suivante", "Ne joue plus", "Continue", "Non la cuisine"):
            with self.subTest(titre=titre):
                self.assertEqual(repondre("joue le titre " + titre),
                                 dict(action="Titre", zone=None, valeur=titre.replace("’", "'"), destination=None))
        self.assertEqual(repondre("La Bohème")["valeur"], "La Bohème")
        self.assertEqual(repondre("peux-tu jouer le titre Merci")["valeur"], "Merci")
        self.assertEqual(repondre("fais-moi écouter le titre Merci")["valeur"], "Merci")
        self.assertEqual(repondre("s’il vous plaît")["action"], "Choisir")
