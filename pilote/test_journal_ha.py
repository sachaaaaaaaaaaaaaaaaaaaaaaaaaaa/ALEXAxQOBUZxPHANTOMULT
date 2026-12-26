"""Transport des scripts simulé, sans accès aux comptes ni au serveur du foyer."""
import unittest
from unittest.mock import patch

import smart_home
from connexion_pc import ErreurPC


class JournalScripts(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("Accès réseau")))
        self.enterContext(patch.object(smart_home, "verifier"))
        ma = self.enterContext(patch.object(smart_home, "MusicAssistant")).return_value
        ma.verifier_serveur.return_value = "serveur-confidentiel"
        self.journal = self.enterContext(patch("journal_pc.noter"))
        self.http = self.enterContext(patch.object(smart_home, "HTTPConnection")).return_value
        self.reponse = self.http.getresponse.return_value
        self.profil = dict(adresse="192.168.10.8", serveur="serveur-confidentiel")
        self.api = smart_home._client(self.profil, 80, "jeton-confidentiel")
        self.script = "/api/config/script/config/studio_maison_" + "f" * 32

    def test_journal_requetes_et_statuts_sans_adresse_ni_script(self):
        for methode, chemin, statut, contenu, niveau in (
                ("GET", "/api/config", 200, b'{"nom":"confidentiel"}', "ok"),
                ("GET", "/api/states", 200, b"[]", "ok"),
                ("GET", self.script, 404, b"", "info"),
                ("POST", self.script, 200, b'{"result":"ok"}', "ok"),
                ("DELETE", self.script, 403, b"confidentiel", "erreur"),
                ("GET", self.script, 200, b"illisible-confidentiel", "erreur")):
            with self.subTest(methode=methode, statut=statut):
                self.journal.reset_mock()
                self.reponse.status = statut
                self.reponse.read.return_value = contenu
                corps = {"alias": "confidentiel"} if methode == "POST" else None
                if niveau == "erreur":
                    with self.assertRaises(ErreurPC):
                        self.api(methode, chemin, corps)
                else:
                    self.api(methode, chemin, corps)
                self.journal.assert_called_once()
                appel = self.journal.call_args
                self.assertEqual(appel.args[0], "Home Assistant")
                self.assertIn(methode, appel.args[1])
                self.assertEqual(appel.kwargs["niveau"], niveau)
                self.assertEqual(appel.kwargs["code"], statut)
                self.assertGreaterEqual(appel.kwargs["duree_ms"], 0)
                for interdit in ("confidentiel", self.profil["adresse"], "/api", "studio_maison_", "f" * 32):
                    self.assertNotIn(interdit, str(appel))

    def test_delai_sans_code_http_ni_texte_du_serveur(self):
        self.http.getresponse.side_effect = TimeoutError("confidentiel")
        with self.assertRaises(ErreurPC):
            self.api("GET", self.script)
        self.assertIn("Délai", str(self.journal.call_args))
        self.assertIsNone(self.journal.call_args.kwargs["code"])
        self.assertEqual(self.journal.call_args.kwargs["niveau"], "erreur")
        self.assertNotIn("confidentiel", str(self.journal.call_args))
