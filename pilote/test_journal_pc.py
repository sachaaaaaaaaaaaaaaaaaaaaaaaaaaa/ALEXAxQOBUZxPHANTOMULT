"""Captures du bureau et du relais dans un profil temporaire, hors réseau."""
from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import alexa_pc
import bureau
import commandes_pc
import connexion_pc
import dialogue_pc
import journal_alexa
import journal_pc as journal
from test_bureau import PROFIL
from test_groupes_pc import profil_groupe, ZONES


class JournalFoyer(unittest.TestCase):
    def setUp(self):
        racine = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=racine, USERPROFILE=racine, HOME=racine))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("Réseau interdit")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Processus interdit")))
        if os.name != "nt":
            for module in (connexion_pc, dialogue_pc, journal):
                self.enterContext(patch.object(module, "_dpapi", side_effect=lambda data, _: data[::-1]))
        self.profil = profil_groupe(dict(deepcopy(PROFIL), compte="a"*64))
        self.profil.update(zones_alexa=ZONES.copy(), modele_alexa=dict(
            serveur=PROFIL["serveur"], skill=PROFIL["skill"], version="1.3", empreinte="modele-fictif"))
        connexion_pc.enregistrer_profil(self.profil)
        self.dossier = connexion_pc.dossier_pc()
        self.assertTrue(self.dossier.is_relative_to(Path(racine).resolve()))
        self.horloge = self.enterContext(patch.object(journal, "time"))
        self.horloge.time_ns.return_value = 1_750_000_000_000_000_000
        self.cle = self.logs()["cle"]

    def logs(self, operation="lire", **options):
        demande = dict(action="journal", operation=operation, cle=getattr(self, "cle", ""))
        demande.update(options)
        resultat = bureau.repondre(json.dumps(demande).encode())
        self.assertTrue(resultat["ok"], resultat["message"])
        return resultat

    def ecrire(self, titre="Événement fictif"):
        journal.noter("Audio", titre, prive="Recherche fictive", profil=self.profil)

    def test_activation_limitee_arret_et_lecture_incrementale(self):
        self.ecrire()
        depart = self.logs()
        self.assertNotIn("prive", depart["evenements"][0])
        self.assertEqual(self.logs("activer")["secondes"], 1800)
        self.horloge.time_ns.return_value += 1799 * 10**9
        self.ecrire("Avant la limite")
        suite = self.logs(apres=depart["dernier"])
        self.assertEqual(suite["secondes"], 1)
        self.assertEqual([e["prive"] for e in suite["evenements"]], ["Recherche fictive"])
        self.horloge.time_ns.return_value += 10**9
        self.ecrire("Après la limite")
        self.assertNotIn("prive", self.logs(apres=suite["dernier"])["evenements"][0])
        self.assertEqual(self.logs()["secondes"], 0)
        self.logs("activer")
        self.logs("arreter")
        self.ecrire()
        self.assertNotIn("prive", self.logs()["evenements"][-1])
        self.assertEqual(self.logs()["total"], 4)

    def test_retour_de_l_horloge_sans_reactivation_de_la_capture_expiree(self):
        self.logs("activer")
        self.horloge.time_ns.return_value += 1801 * 10**9
        self.assertEqual(self.logs()["secondes"], 0)
        self.horloge.time_ns.return_value -= 500 * 10**9
        self.ecrire()
        vue = self.logs()
        self.assertEqual(vue["secondes"], 0)
        self.assertNotIn("prive", vue["evenements"][-1])

    def test_sessions_distinctes_et_restauration_du_contexte(self):
        with journal.suivi(self.profil, session="d"*64):
            journal.noter("Dialogue", "A")
            with journal.suivi(self.profil, session="b"*64):
                journal.noter("Dialogue", "B")
            journal.noter("Dialogue", "C")
        journal.noter("Dialogue", "Sans contexte")
        avant, autre, apres = self.logs()["evenements"]
        self.assertEqual((avant["tour"], avant["session"]), (apres["tour"], apres["session"]))
        self.assertNotEqual(autre["tour"], avant["tour"])
        self.assertNotEqual(autre["session"], avant["session"])

    def test_retention_par_nombre_age_et_effacement(self):
        self.assertEqual(journal.LIMITE, 1000)
        with patch.object(journal, "LIMITE", 3):
            for i in range(5):
                self.ecrire(f"Trace {i}")
        reste = self.logs()
        self.assertEqual([e["titre"] for e in reste["evenements"]], ["Trace 2", "Trace 3", "Trace 4"])
        self.horloge.time_ns.return_value += 24 * 3600 * 10**9
        self.assertEqual(self.logs()["total"], 0)
        self.logs("activer")
        self.ecrire()
        curseur = self.logs()["dernier"]
        vide = self.logs("effacer")
        self.assertEqual((vide["total"], vide["secondes"], vide["evenements"]), (0, 0, []))
        self.ecrire()
        self.assertGreater(self.logs(apres=curseur)["evenements"][0]["id"], curseur)

    def test_journal_chiffre_et_masquage_avant_stockage(self):
        self.logs("activer")
        exemples = [self.profil[k] for k in ("jeton", "compte", "skill", "adresse", "serveur", "qobuz")]
        exemples += ["prive@example.invalid", "https://exemple.invalid/a", "123456789", "phrase-confidentielle"]
        texte = "Piste fictive\n" + " ".join(exemples[:-1]) + "\tAuthorization: Bearer " + exemples[-1]
        journal.noter("Qobuz", "Recherche du catalogue", prive=texte, code=200, duree_ms=17, profil=self.profil)
        (trace,) = self.logs()["evenements"]
        self.assertIn("Piste fictive", trace["prive"])
        self.assertIn("[masqué]", trace["prive"])
        self.assertEqual((trace["code"], trace["duree_ms"]), (200, 17))
        db = next(self.dossier.glob("logs-*.sqlite3"))
        self.assertNotIn(b"Piste fictive", db.read_bytes())
        self.assertNotIn(b"Recherche du catalogue", db.read_bytes())
        with closing(sqlite3.connect(db)) as connexion:
            chiffre = connexion.execute("SELECT contenu FROM traces").fetchone()[0]
        clair = json.loads(journal._dpapi(chiffre, False))
        for interdit in exemples:
            self.assertNotIn(interdit, clair["prive"])

    def test_foyer_suivant_ne_lit_ni_ne_modifie_le_journal_precedent(self):
        self.logs("activer")
        self.ecrire()
        autre = dict(self.profil, compte="b"*64)
        connexion_pc.enregistrer_profil(autre)
        self.ecrire("Écriture tardive")
        vue = self.logs()
        self.assertNotEqual(vue["cle"], self.cle)
        self.assertEqual((vue["total"], vue["secondes"]), (0, 0))
        for operation in ("effacer", "activer", "arreter"):
            with self.assertRaises(connexion_pc.ErreurPC):
                bureau.executer(dict(action="journal", operation=operation, cle=self.cle))
        with self.assertRaises(connexion_pc.ErreurPC):
            journal.consulter(self.profil, {})
        connexion_pc.enregistrer_profil(self.profil)
        self.assertEqual(self.logs()["total"], 1)

    def test_pas_de_boucle_sur_les_sondes_et_le_journal(self):
        with patch.object(bureau, "etat", return_value={"ok": True}):
            for _ in range(3):
                self.assertTrue(bureau.repondre(b'{"action":"etat"}')["ok"])
                self.assertEqual(self.logs()["total"], 0)
        self.assertTrue(bureau.repondre(b'{"action":"journal_micro","evenement":"ouvert"}')["ok"])
        self.assertFalse(bureau.repondre(b'{"action":"journal_micro","evenement":"texte libre"}')["ok"])
        (trace,) = self.logs()["evenements"]
        self.assertEqual(trace["source"], "Micro")
        self.assertNotIn("prive", trace)

    def test_erreur_du_journal_ne_bloque_pas_le_dialogue(self):
        demande = self.demande("AMAZON.StopIntent")
        with patch.object(alexa_pc, "terminer"), patch.object(journal, "_base", side_effect=sqlite3.OperationalError):
            reponse = alexa_pc.traiter(demande)
            self.assertTrue(reponse["response"]["shouldEndSession"])
            self.assertEqual(reponse["response"]["outputSpeech"]["text"], "À bientôt.")
            self.assertFalse(bureau.repondre(b'{"action":"journal"}')["ok"])
        self.assertFalse(journal.en_cours())
        self.assertEqual(self.logs()["total"], 0)

    def test_traces_illisibles_ignorees_sans_perdre_la_suite(self):
        self.ecrire("Avant")
        with closing(sqlite3.connect(next(self.dossier.glob("logs-*.sqlite3")))) as db, db:
            db.execute("UPDATE traces SET contenu=?", (b"incorrect",))
        self.ecrire("Après")
        resultat = self.logs()
        self.assertEqual(resultat["ignores"], 1)
        self.assertEqual([e["titre"] for e in resultat["evenements"]], ["Après"])

    def demande(self, nom, trace="abcdef123456", **champs):
        return dict(type="IntentRequest", skill=self.profil["skill"], compte=self.profil["compte"],
                    session="f"*64, appareil="e"*64, trace=trace,
                    intent=dict(name=nom, slots={c: {"value": v} for c, v in champs.items()}))

    def test_choix_reponse_et_correspondance_avec_le_relais(self):
        self.logs("activer")
        demande = self.demande("ChoisirPiece", zone="terrasse")
        suite = self.demande("MusiqueIci", "abcde1234567", recherche="Nuages")
        journal_alexa.evenement_relais("STUDIO_EVT abcdef123456 RECU 1\n", self.profil)
        with patch.object(connexion_pc, "HTTPConnection") as canal, patch.object(alexa_pc, "prolonger"), \
                patch.object(alexa_pc, "terminer"), \
                patch.object(commandes_pc, "executer_voix", return_value="Lecture demandée.") as ordre:
            info = canal.return_value.getresponse.return_value
            info.status = 200
            info.read.return_value = json.dumps({"server_id": self.profil["serveur"]}).encode()
            question = alexa_pc.traiter(demande)["response"]
            self.assertEqual(question["directives"][0]["type"], "Dialog.ElicitSlot")
            canal.assert_not_called()
            journal_alexa.evenement_relais("STUDIO_EVT abcdef123456 REPONSE 84\n", self.profil)
            reponse = alexa_pc.traiter(suite)["response"]
            self.assertEqual(ordre.call_args.args[2]["zone"], "Terrasse")
        traces = self.logs()["evenements"]
        self.assertEqual((traces[0]["source"], traces[0]["tour"]), ("Relais", demande["trace"]))
        self.assertEqual({e["tour"] for e in traces}, {demande["trace"], suite["trace"]})
        envoi, retour = [e for e in traces if e["source"] == "Music Assistant"]
        self.assertEqual((envoi["tour"], retour["tour"]), (suite["trace"], suite["trace"]))
        self.assertEqual((envoi["detail"], retour["code"], retour["niveau"]), ("GET", 200, "ok"))
        self.assertGreaterEqual(retour["duree_ms"], 0)
        self.assertNotIn(self.profil["serveur"], json.dumps(traces))
        sessions = {e["session"] for e in traces if e["source"] != "Relais"}
        self.assertEqual(len(sessions), 1)
        self.assertRegex(next(iter(sessions)), r"^[0-9a-f]{10}$")
        prive = [e.get("prive") for e in traces]
        self.assertIn(question["outputSpeech"]["text"], prive)
        self.assertIn("recherche = Nuages", prive)
        self.assertIn(reponse["outputSpeech"]["text"], prive)
        for champ in ("compte", "session", "skill", "appareil"):
            self.assertNotIn(demande[champ], json.dumps(traces))

    def test_aucun_texte_prive_par_defaut_ou_depuis_un_compte_refuse(self):
        demande = self.demande("ChoisirPiece", zone="terrasse")
        with patch.object(alexa_pc, "prolonger"):
            alexa_pc.traiter(demande)
        self.logs("activer")
        alexa_pc.traiter(dict(demande, compte="b"*64))
        traces = self.logs()["evenements"]
        self.assertFalse(any("prive" in t for t in traces))
        self.assertNotIn("terrasse", json.dumps(traces).lower())
        self.assertTrue(any(t["niveau"] == "alerte" for t in traces))

    def test_messages_du_relais_strictement_limites(self):
        for ligne in ("READY 4545", "STUDIO_EVT abcdef123456 ERREUR 5", "STUDIO_EVT abcdef123456 RECU -1",
                      "STUDIO_EVT URL RECU 2", "STUDIO_EVT abcdef123456 RECU 4 texte"):
            journal_alexa.evenement_relais(ligne, self.profil)
        journal_alexa.evenement_relais("STUDIO_EVT abcdef123456 ATTENTE 4700\n", self.profil)
        (trace,) = self.logs()["evenements"]
        self.assertEqual((trace["source"], trace["niveau"], trace["duree_ms"]), ("Relais", "alerte", 4700))
