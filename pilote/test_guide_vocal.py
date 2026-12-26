"""Parcours vocaux du guide par étapes, sur comptes et lecteurs fictifs."""
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import commandes_pc
import dialogue_pc
import test_conversation_pc
from connexion_pc import ErreurPC
from test_dialogue_pc import AUTRE
from test_testeur_vocal import foyer


class GuideVocal(unittest.TestCase):
    def setUp(self):
        racine = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HOME=racine, USERPROFILE=racine, LOCALAPPDATA=racine))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Processus interdit")))
        # Réutiliser le dialogue simulé sans hériter de ses autres scénarios.
        self.pc = test_conversation_pc.Conversation()
        self.addCleanup(self.pc.doCleanups)
        self.pc.setUp()
        self.ordre = self.enterContext(patch.object(commandes_pc, "executer_voix", return_value="Commande reçue."))
        self.horloge = self.enterContext(patch.object(dialogue_pc, "time"))
        self.horloge.time.return_value = 10_000
        self.configurer()

    def configurer(self, zones=("Séjour", "Terrasse"), auto=False, enchainer=True):
        self.pc.profil["zones_alexa"] = list(zones)
        modele = foyer(list(zones))["modele_alexa"]
        self.pc.profil["modele_alexa"]["empreinte"] = modele["empreinte"]
        self.pc.regler(mode="aucun", pas_a_pas=auto, enchainer=enchainer)

    def dire(self, texte, **contexte):
        return self.pc.envoyer("IntentRequest", "MusiqueIci", {"recherche": {"value": texte}}, **contexte)

    def question(self, reponse):
        self.assertFalse(reponse["shouldEndSession"])
        self.assertTrue(reponse["outputSpeech"]["text"])
        self.assertIn("directives", reponse)
        directive, = reponse["directives"]
        self.assertEqual(directive["type"], "Dialog.ElicitSlot")
        self.assertEqual(directive["slotToElicit"], "recherche")
        self.assertEqual(directive["updatedIntent"]["name"], "MusiqueIci")
        return reponse["outputSpeech"]["text"]

    def guider(self, *mots):
        self.question(self.pc.dire("GuideIci"))
        for mot in mots:
            self.question(self.dire(mot))
        self.sans_commande()

    def sans_commande(self):
        self.ordre.assert_not_called()
        self.pc.api.verifier_serveur.assert_not_called()
        self.pc.api.assert_not_called()

    def verifier_ordre(self, action, zone, valeur=""):
        self.ordre.assert_called_once()
        self.assertEqual(self.ordre.call_args.args[2], dict(action=action, zone=zone, valeur=valeur,
                                                         destination=None))

    def test_demarrage_sur_demande_et_nom_d_artiste_en_deux_fragments(self):
        self.assertNotIn("directives", self.pc.envoyer())
        self.guider("terrasse", "écouter", "artiste", "Claude", "suite")
        recapitulatif = self.question(self.dire("Exemple"))
        self.assertIn("claude exemple", recapitulatif.casefold())
        self.assertIn("terrasse", recapitulatif.casefold())
        self.sans_commande()
        self.assertFalse(self.dire("oui")["shouldEndSession"])
        self.verifier_ordre("Artiste", "Terrasse", "Claude Exemple")
        self.dire("oui")
        self.pc.dire("AMAZON.YesIntent")
        self.ordre.assert_called_once()

    def test_demarrage_automatique_et_validation_en_mode_non_enchaine(self):
        self.configurer(zones=["Séjour"], auto=True, enchainer=False)
        accueil = self.pc.envoyer(debut=True)
        self.assertFalse(accueil["shouldEndSession"])
        self.assertIn("séjour", accueil["outputSpeech"]["text"].casefold())
        self.assertTrue(accueil["reprompt"]["outputSpeech"]["text"])
        self.assertNotIn("directives", accueil)  # Dialog.ElicitSlot exige une intention.
        self.question(self.pc.dire("GuideEcouterIci"))
        self.question(self.pc.dire("GuideTitreIci"))
        self.question(self.dire("Nuages"))
        self.sans_commande()
        self.assertTrue(self.pc.dire("AMAZON.YesIntent")["shouldEndSession"])
        self.verifier_ordre("Titre", "Séjour", "Nuages")

    def test_enchainement_des_actions_dans_la_piece_retenue(self):
        self.guider("terrasse")
        for i, (mot, action) in enumerate((
                ("pause", "Pause"), ("reprendre", "Reprendre"), ("suivant", "Suivant"),
                ("précédent", "Precedent"), ("coupe le son", "Muet"), ("remets le son", "Son"),
                ("quel est le titre en cours", "Info"), ("arrête la musique", "Arreter"))):
            with self.subTest(mot=mot):
                self.question(self.dire(mot))
                self.assertEqual(self.ordre.call_count, i)
                self.assertFalse(self.dire("oui")["shouldEndSession"])
                self.assertEqual(self.ordre.call_count, i + 1)
                demande = self.ordre.call_args.args[2]
                self.assertEqual((demande["action"], demande["zone"]), (action, "Terrasse"))
        self.assertTrue(self.pc.dire("AMAZON.StopIntent")["shouldEndSession"])

    def test_non_remplace_le_nom_sans_reutiliser_le_fragment_refuse(self):
        self.guider("séjour", "écouter", "artiste", "Claude")
        self.question(self.pc.dire("AMAZON.NoIntent"))
        self.question(self.dire("Lila"))
        self.question(self.pc.dire("GuideSuiteIci"))
        self.question(self.dire("Orme"))
        self.sans_commande()
        self.pc.dire("AMAZON.YesIntent")
        self.verifier_ordre("Artiste", "Séjour", "Lila Orme")

    def test_retour_et_recommencer_changent_la_decision_sans_executer(self):
        self.guider("séjour", "écouter", "titre", "Nuages")
        self.question(self.pc.dire("GuideRecommencerIci"))
        self.question(self.dire("terrasse"))
        self.question(self.dire("pause"))
        self.question(self.pc.dire("GuideRetourIci"))
        self.question(self.dire("reprendre"))
        self.sans_commande()
        self.dire("oui")
        self.verifier_ordre("Reprendre", "Terrasse")

    def test_repeter_et_aide_preservent_la_question(self):
        self.guider("séjour", "écouter", "album", "Horizon")
        for mot in ("répète", "aide", "AMAZON.RepeatIntent", "AMAZON.HelpIntent"):
            reponse = self.pc.dire(mot) if mot.startswith("AMAZON.") else self.dire(mot)
            self.assertFalse(reponse["shouldEndSession"])
            if mot in ("répète", "AMAZON.RepeatIntent"):
                self.assertIn("horizon", reponse["outputSpeech"]["text"].casefold())
        self.sans_commande()
        self.dire("oui")
        self.verifier_ordre("Album", "Séjour", "Horizon")

    def test_validation_ambigue_ou_incomplete_ne_joue_pas_le_titre(self):
        self.guider("terrasse", "écouter", "titre", "Nuages")
        self.pc.dire("AMAZON.FallbackIntent")
        self.pc.dire("MusiqueIci")
        for mots in ("euh", "oui mais non", "oui puis coupe le son"):
            self.dire(mots)
        self.sans_commande()

    def test_une_seule_piece_avec_nom_obligatoire(self):
        self.pc.profil["piece_explicite"] = True
        self.configurer(zones=["Terrasse"], auto=True)
        self.pc.envoyer(debut=True)
        self.pc.dire("PauseIci")
        self.dire("oui")
        self.sans_commande()
        self.question(self.pc.dire("ChoisirPiece", zone="terrasse"))
        self.question(self.pc.dire("GuideVolumeIci"))
        self.question(self.dire("quatre"))
        self.sans_commande()
        self.pc.dire("AMAZON.YesIntent")
        self.verifier_ordre("Volume", "Terrasse", "4")

    def test_volume_dicte_plafond_et_correction(self):
        # Le plafond du Séjour simulé est de 4 %.
        self.guider("séjour", "volume")
        self.question(self.dire("cinq"))
        self.question(self.dire("oui"))
        self.sans_commande()
        self.question(self.dire("trois"))
        self.question(self.dire("non"))
        self.question(self.dire("deux"))
        self.sans_commande()
        self.dire("oui")
        self.verifier_ordre("Volume", "Séjour", "2")

    def test_chiffre_negatif_ne_devient_pas_une_valeur_positive(self):
        for numero, action in enumerate(("volume", "minuterie")):
            with self.subTest(action=action):
                self.pc.session = str(numero)*64
                self.ordre.reset_mock()
                self.pc.api.reset_mock()
                self.guider("séjour", action)
                self.question(self.dire("-2"))
                self.dire("oui")
                self.sans_commande()

    def test_la_baisse_du_plafond_annule_la_decision_en_attente(self):
        self.guider("séjour", "volume", "quatre")
        self.pc.profil["pieces"]["Séjour"]["plafond"] = 2
        self.dire("oui")
        self.sans_commande()

    def test_le_refus_du_lecteur_ne_rearme_pas_la_confirmation(self):
        self.guider("séjour", "minuterie", "vingt-cinq minutes")
        self.ordre.side_effect = ErreurPC("Lecteur de test indisponible.")
        self.dire("oui")
        self.dire("oui")
        self.verifier_ordre("Minuterie", "Séjour", "25")

    def test_la_sonde_de_routage_ne_recupere_pas_le_guide(self):
        self.guider("terrasse", "pause")
        marque = self.pc.dossier / "sonde-test.active"
        marque.touch()
        try:
            self.pc.envoyer(session="e"*64, debut=True)
        finally:
            marque.unlink()
        self.sans_commande()
        self.dire("oui")
        self.verifier_ordre("Pause", "Terrasse")

    def test_reprendre_apres_silence_redemande_confirmation(self):
        self.guider("terrasse", "pause")
        self.assertEqual(self.pc.envoyer("SessionEndedRequest", raison="EXCEEDED_MAX_REPROMPTS"), {})
        self.horloge.time.return_value += 95
        self.pc.session = "e" * 64
        self.assertFalse(self.pc.envoyer(debut=True)["shouldEndSession"])
        self.question(self.pc.dire("AMAZON.YesIntent"))
        self.sans_commande()
        self.dire("oui")
        self.verifier_ordre("Pause", "Terrasse")

    def test_attends_et_ancienne_session_ne_valident_pas_la_reprise(self):
        self.guider("séjour", "écouter", "playlist", "Rivages")
        self.assertTrue(self.pc.dire("GuideAttendreIci")["shouldEndSession"])
        self.horloge.time.return_value += 250
        ancienne, self.pc.session = self.pc.session, "f"*64
        offre = self.pc.envoyer(debut=True)
        self.assertNotIn("rivages", offre["outputSpeech"]["text"].casefold())
        self.dire("oui", session=ancienne)
        self.pc.envoyer("SessionEndedRequest", session=ancienne, raison="USER_INITIATED")
        self.question(self.dire("oui"))
        self.sans_commande()
        self.dire("oui")
        self.verifier_ordre("Playlist", "Séjour", "Rivages")

    def test_un_oui_tardif_ne_consomme_pas_une_demande_suspendue(self):
        for i, fin in enumerate(("attends", "silence")):
            with self.subTest(fin=fin):
                self.ordre.reset_mock()
                self.pc.api.reset_mock()
                self.pc.session = str(2*i) * 64
                self.guider("séjour", "volume", "trois")
                if fin == "attends":
                    self.assertTrue(self.dire("attends")["shouldEndSession"])
                else:
                    self.pc.envoyer("SessionEndedRequest", raison="EXCEEDED_MAX_REPROMPTS")
                self.horloge.time.return_value += 20
                self.dire("oui")
                self.pc.dire("AMAZON.YesIntent")
                self.sans_commande()
                # L'ancienne session n'a consommé ni le choix ni sa confirmation.
                self.pc.session = str(2*i + 1) * 64
                self.pc.envoyer(debut=True)
                self.question(self.dire("oui"))
                self.sans_commande()
                self.pc.dire("AMAZON.YesIntent")
                self.verifier_ordre("Volume", "Séjour", "3")

    def test_pas_de_reouverture_sur_un_appareil_sans_identifiant(self):
        self.pc.envoyer("IntentRequest", "GuideIci", appareil=None)
        for mot in ("terrasse", "pause"):
            self.question(self.dire(mot, appareil=None))
        self.pc.envoyer("SessionEndedRequest", raison="EXCEEDED_MAX_REPROMPTS", appareil=None)
        self.pc.session = "f"*64
        self.pc.envoyer(debut=True, appareil=None)
        self.dire("oui", appareil=None)
        self.dire("oui", appareil=None)
        self.sans_commande()

    def test_expiration_apres_cinq_minutes_ne_valide_rien(self):
        self.guider("terrasse", "pause")
        self.horloge.time.return_value += 301
        self.dire("oui")
        self.pc.session = "e" * 64
        self.pc.envoyer(debut=True)
        self.pc.dire("AMAZON.YesIntent")
        self.dire("oui")
        self.sans_commande()

    def test_autre_echo_et_autre_compte_ne_valident_pas_le_choix(self):
        self.guider("terrasse", "pause")
        self.dire("oui", appareil=AUTRE)
        self.pc.envoyer(appareil=AUTRE, session="e"*64, debut=True)
        self.dire("oui", appareil=AUTRE, session="e"*64)
        self.dire("oui", compte="f"*64)
        self.sans_commande()
        self.dire("oui")
        self.verifier_ordre("Pause", "Terrasse")

    def test_arret_explicite_annule_le_choix_sans_ordre_audio(self):
        for i, mot in enumerate(("AMAZON.StopIntent", "AMAZON.CancelIntent", "stop", "annule")):
            with self.subTest(mot=mot):
                self.pc.session = str(i)*64
                self.guider("terrasse", "pause")
                fin = self.pc.dire(mot) if mot.startswith("AMAZON.") else self.dire(mot)
                self.assertTrue(fin["shouldEndSession"])
                self.pc.envoyer(session="e"*64, debut=True)
                self.dire("oui", session="e"*64)
                self.dire("oui", session="e"*64)
                self.sans_commande()

    def test_oui_hors_guide_ne_lance_aucune_recherche(self):
        self.dire("oui")
        self.pc.dire("AMAZON.YesIntent")
        self.sans_commande()

    def test_un_controle_ou_une_hesitation_ne_devient_pas_un_nom(self):
        self.guider("séjour", "écouter", "artiste")
        for mots in ("je ne sais pas", "je sais pas", "euh", "mets pause", "arrête la musique", "oui"):
            with self.subTest(mots=mots):
                question = self.question(self.dire(mots))
                self.assertIn("quel artiste", question.casefold())
        self.sans_commande()
        self.question(self.dire("Lila"))
        self.dire("oui")
        self.verifier_ordre("Artiste", "Séjour", "Lila")

    def test_commande_directe_inchangee_quand_le_guide_est_facultatif(self):
        self.pc.envoyer(debut=True)
        self.pc.dire("PauseIci")
        # Le choix implicite reste à la charge de l'exécuteur habituel.
        self.verifier_ordre("Pause", None)
