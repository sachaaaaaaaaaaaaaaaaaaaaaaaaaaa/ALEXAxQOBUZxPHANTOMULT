"""Fin de dialogue et réponse du relais, uniquement sur un foyer fictif."""
from contextlib import nullcontext
import unittest
from unittest.mock import patch

import interruption_pc as audio
import journal_alexa
import test_interruption_pc as essais


class Communication(unittest.TestCase):
    def setUp(self):
        self.journal = self.enterContext(patch.object(journal_alexa, "noter"))
        self.suivi = self.enterContext(patch.object(journal_alexa, "suivi", return_value=nullcontext()))
        self.profil = {"compte": "c" * 64, "skill": "skill-fictive"}

    def test_journal_ne_confirme_pas_la_reception_par_amazon(self):
        for code in ("REPONSE", "HTTP", "COUPURE"):
            journal_alexa.evenement_relais("STUDIO_EVT abcdef123456 " + code + " 75\n", self.profil)
        self.assertEqual([appel.args[1] for appel in self.journal.call_args_list],
                         ["Réponse prête", "Écriture HTTP terminée", "Connexion HTTP interrompue"])
        self.assertEqual(self.journal.call_args_list[-1].args[3], "erreur")
        self.assertEqual(self.journal.call_args_list[1].kwargs["code"], 200)
        for code, statut in (("HTTPREFUS", 400), ("HTTPBUSY", 503)):
            journal_alexa.evenement_relais("STUDIO_EVT abcdef123456 " + code + " 75", self.profil)
            self.assertEqual(self.journal.call_args.kwargs["code"], statut)

    def test_canal_prive_limite_au_compte_et_a_la_session(self):
        signal = "STUDIO_FIN " + self.profil["compte"] + " " + essais.AMAZON
        with patch.object(audio, "terminer") as fin:
            for invalide in (signal.replace("c", "a"), signal + " autre", signal + "\n\n",
                             signal[:-1], signal.replace("STUDIO_FIN", "STUDIO_EVT")):
                journal_alexa.evenement_relais(invalide, self.profil)
            journal_alexa.evenement_relais(signal, dict(self.profil, alexa_desactivee=True))
            fin.assert_not_called()
            journal_alexa.evenement_relais(signal + "\n", self.profil)
            fin.assert_called_once_with(self.profil, essais.AMAZON)
        self.journal.assert_not_called()
        self.suivi.assert_not_called()

    def test_fin_de_secours_preserve_le_delai_et_la_priorite_d_une_pause_volontaire(self):
        for pause in (False, True):
            with self.subTest(pause=pause):
                cas = essais.Interruption()
                cas.setUp()
                try:
                    cas.profil["compte"] = self.profil["compte"]
                    cas.surveiller()
                    self.assertTrue(cas.ouvrir())
                    cas.avancer()
                    self.assertTrue(audio.prolonger(cas.profil, essais.AMAZON))
                    cas.avancer(6.7)
                    if pause:
                        audio.annuler(cas.profil, ["Salon"], "Pause")
                    ligne = "STUDIO_FIN " + cas.profil["compte"] + " " + essais.AMAZON
                    journal_alexa.evenement_relais(ligne, cas.profil)
                    cas.avancer(1)
                    journal_alexa.evenement_relais(ligne, cas.profil)
                    self.assertEqual(cas.commandes, [(essais.PC, "pause")])
                    cas.avancer(1)
                    attendu = [(essais.PC, "pause")] + ([] if pause else [(essais.PC, "play")])
                    self.assertEqual(cas.commandes, attendu)
                    cas.avancer(20)
                    self.assertEqual(cas.commandes, attendu)
                finally:
                    cas.doCleanups()
