"""Passerelle Alexa de développement vers Music Assistant dans le foyer associé."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
from urllib.error import HTTPError, URLError

from connexion_pc import (ErreurPC, MusicAssistant, autoriser, charger_profil,
                          dossier_pc, enregistrer_profil, node_pc, runtime_alexa)
from console_pc import associer, associer_apres_liaison, changer_service, restaurer, sonde_en_cours
from controle_pc import commande_pc
from dialogue_pc import (CHOIX_EXPIRE, GUIDE_EXPIRE, contexte_dialogue, lier_dialogue, observer_echo,
                         oublier_guide, prendre_guide, prendre_piece, retenir_guide, retenir_piece, suspendre_guide)
import guide_vocal
from interruption_pc import ouvrir, prolonger, terminer, annuler as priorite_utilisateur
from lambda_function import MEDIA, NAMES, Refus
from modele_pieces import QUESTION_MUSIQUE, resoudre, zones_actives
from tunnel_pc import PORT_RELAIS, environnement, tunnel_fixe
from pieces_pc import commande_pieces
from journal_pc import noter, suivi
from journal_alexa import evenement_relais, traiter_avec_journal


ACCUEIL = "Studio Maison est prêt. Que voulez-vous faire ? Pour avancer pas à pas, dites guide-moi."
FERMER = {"AMAZON.StopIntent", "AMAZON.CancelIntent", "AMAZON.NavigateHomeIntent"}


def repondre(texte, ouvert=False, relance=True):
    contenu = {"outputSpeech": {"type": "PlainText", "text": texte}, "shouldEndSession": not ouvert}
    if ouvert and relance:
        contenu["reprompt"] = {"outputSpeech": {"type": "PlainText", "text": "Quelle commande musicale ?"}}
    return {"version": "1.0", "response": contenu}


def _accueil(profil):
    if not zones_actives(profil):
        return "Studio Maison est prêt. Synchronisez vos pièces dans Commandes Alexa sur le PC."
    return ACCUEIL


def _reference(demande, champ):
    valeur = demande.get(champ)
    return valeur if isinstance(valeur, str) and re.fullmatch(r"[a-f0-9]{64}", valeur) else None


def _ouvrir_dialogue(profil, session, appareil, reglages, piece_echo):
    if not session:
        return repondre(_accueil(profil), ouvert=True)
    if sonde_en_cours():
        noter("Relais", "Contrôle du routage en cours", "Ouverture sans interruption du lecteur.")
        return repondre(_accueil(profil), ouvert=True)
    if appareil and observer_echo(profil, appareil):
        return repondre("Appareil détecté. Confirmez sa pièce sur le PC.")
    zones = reglages["zones"]
    if piece_echo is not None:
        zones = [piece_echo] if piece_echo in zones else []
    if zones and reglages["mode"] != "aucun":
        ouvrir(profil, session, zones, reglages)
    if profil.get("modele_alexa") and zones_actives(profil):
        precedent = prendre_guide(profil, session, appareil, reouvrir=True)
        if precedent and precedent is not GUIDE_EXPIRE:
            phase = precedent["phase"].removeprefix("reprise_")
            etape = dict(precedent, phase="reprise_" + phase)
            return _question_guide(profil, session, appareil, etape, lancement=True)
        if reglages.get("pas_a_pas"):
            return _question_guide(profil, session, appareil, guide_vocal.commencer(profil), lancement=True)
    texte = "Studio Maison est prêt." if reglages["enchainer"] else _accueil(profil)
    return repondre(texte, ouvert=True, relance=not reglages["enchainer"])


def _demander_musique(profil, session, appareil, zone, categorie=None):
    if not session or not zone or zone == "*":
        raise Refus("Précisez la pièce et ce que vous voulez écouter.")
    retenir_piece(profil, session, appareil, zone, categorie)
    noter("Dialogue", "Pièce retenue", "Une réponse attendue dans les 45 secondes.", prive=zone)
    question = {"Titre": "Quel titre ?", "Artiste": "Quel artiste ?",
                "Album": "Quel album ?", "Playlist": "Quelle playlist ?"}.get(categorie, QUESTION_MUSIQUE)
    resultat = repondre(f"{zone}. {question}", ouvert=True, relance=False)
    resultat["response"]["directives"] = _ecouter_reponse()
    return resultat


def _ecouter_reponse():
    return [{
        "type": "Dialog.ElicitSlot", "slotToElicit": "recherche",
        "updatedIntent": {"name": "MusiqueIci", "confirmationStatus": "NONE",
                          "slots": {"recherche": {"name": "recherche", "confirmationStatus": "NONE"}}}
    }]


def _question_guide(profil, session, appareil, etape, avant="", *, lancement=False):
    texte = guide_vocal.question(profil, etape)
    retenir_guide(profil, session, appareil, etape)
    noter("Dialogue", "Guide pas à pas", etape["phase"])
    resultat = repondre((avant + " " + texte).strip(), ouvert=True)
    resultat["response"]["reprompt"]["outputSpeech"]["text"] = texte
    # Une ouverture n'est pas encore une intention. Le premier mot doit
    # pouvoir être reconnu par le modèle, sans directive de dialogue.
    if not lancement:
        resultat["response"]["directives"] = _ecouter_reponse()
    return resultat


def _guider(profil, session, appareil, etape, intention, enchainer, retour, signal):
    if etape is GUIDE_EXPIRE:
        return retour("La demande a expiré. Dites guide-moi pour recommencer.")
    suivant, intro = guide_vocal.avancer(profil, etape, intention)
    if suivant.get("phase") == "fin":
        return retour(intro, fermer=True)
    if suivant.get("phase") == "attendre":
        if appareil:
            retenir_guide(profil, session, appareil, etape)
            suspendre_guide(profil, session, appareil, explicite=True)
            return retour("D’accord. Rouvrez Studio Maison sur cet appareil dans les cinq minutes.", fermer=True)
        return _question_guide(profil, session, appareil, etape,
                               "Je ne peux pas garder votre demande après la fermeture sur cet appareil.")
    if "phase" in suivant:
        return _question_guide(profil, session, appareil, suivant, intro)
    # La confirmation a été retirée sous verrou avant l'ordre. Ne jamais la
    # reconstituer, même après un refus du lecteur ou une réponse tardive.
    noter("Dialogue", "Choix confirmé", suivant["action"])
    try:
        message = _executer_decision(profil, suivant, signal)
    except (Refus, ErreurPC) as exc:
        noter("Dialogue", "Commande guidée non confirmée", niveau="alerte")
        message = str(exc)
    if not enchainer:
        return retour(message, fermer=True)
    suite = dict(phase="action", zone=suivant["zone"], action="", valeur="")
    return _question_guide(profil, session, appareil, suite, message)


def _commande_dialogue(profil, intention, piece_echo, lecture_envoyee=None, *,
                       session=None, appareil=None, attente=None):
    from commandes_pc import modele_actuel
    from modele_pieces import decoder, suite_musicale
    if not modele_actuel(profil):
        raise Refus("Vérifiez les pièces du foyer dans Commandes Alexa.")
    if intention["name"].startswith("Raccourci"):
        from raccourcis_pc import decoder_raccourci
        ordre = decoder_raccourci(intention, profil)
        if attente and ordre["zone"] != attente[0]:
            raise Refus("Précisez la pièce associée à ce raccourci.")
    elif attente:
        if intention["name"] == "MusiqueIci" and not intention.get("slots"):
            return _demander_musique(profil, session, appareil, *attente)
        ordre = suite_musicale(intention, profil["zones_alexa"], profil=profil, piece=attente[0])
        if ordre["action"] == "AnnulerChoix":
            noter("Dialogue", "Choix annulé", "Aucune commande au lecteur.")
            return "D’accord."
        if ordre["zone"] is None:
            if attente == CHOIX_EXPIRE:
                raise Refus("Le choix a expiré. Précisez le nom de la pièce.")
            ordre["zone"] = attente[0]
            if ordre["action"] == "Musique" and attente[1]:
                ordre["action"] = attente[1]
    else:
        # Décoder d’abord le modèle publié. Une pièce disparue ne doit
        # jamais devenir implicite ou viser une autre pièce du foyer.
        ordre = decoder(intention, profil["zones_alexa"])
    if ordre["action"] == "Preciser":
        raise Refus("Je n’ai rien changé. Dites une seule commande affirmative à la fois.")
    if ordre["action"] == "Choisir":
        return _demander_musique(profil, session, appareil, ordre["zone"], ordre.get("valeur") or None)
    if ordre["zone"] is None and profil.get("piece_explicite") is True:
        raise Refus("Précisez le nom de la pièce.")
    if ordre["zone"] is None and piece_echo is not None:
        if not piece_echo:
            raise Refus("Réassociez cet Echo dans Conversation ou nommez la pièce.")
        ordre["zone"] = piece_echo
        noter("Dialogue", "Pièce de l’Echo", prive=piece_echo)
    return _executer_decision(profil, ordre, lecture_envoyee)


def _executer_decision(profil, ordre, lecture_envoyee):
    from commandes_pc import executer_voix
    noter("Dialogue", "Commande décodée", ordre["action"], prive=ordre.get("valeur"))
    if ordre["action"] == "AnnulerMinuterie":
        return executer_voix(None, profil, ordre)
    options = {}
    if (lecture_envoyee is not None and ordre["action"] in (*MEDIA, "Musique")
            and ordre["zone"] != "*"):
        # Une diffusion « partout » doit conserver son bilan par pièce.
        options["lecture_envoyee"] = lecture_envoyee
    service = MusicAssistant(profil["adresse"], profil["jeton"], **options)
    service.verifier_serveur(profil["serveur"])
    return executer_voix(service, profil, ordre)


def traiter(demande, *, signaler_lecture=None):
    try:
        profil = charger_profil()
        if (not isinstance(demande, dict) or demande.get("skill") != profil["skill"]
                or profil.get("alexa_desactivee")):
            return repondre("Cette skill n’est pas autorisée.")
        compte = demande.get("compte")
        if not isinstance(compte, str) or not re.fullmatch("[a-f0-9]{64}", compte):
            return repondre("Compte Alexa absent.")
        if compte != profil.get("compte"):
            noter("Alexa", "Accès refusé", "Compte non associé à cette installation.", "alerte", profil=profil)
            return repondre("Ce compte Alexa n’est pas associé à ce PC.")
    except (Refus, ErreurPC) as erreur:
        return repondre(str(erreur))
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return repondre("Vérifiez la configuration sur le PC.")
    return traiter_avec_journal(profil, demande, _traiter_autorise, signaler_lecture)


def _traiter_autorise(profil, demande, signaler_lecture):
    session = None
    enchainer = False

    def retour(texte, fermer=False):
        ouvert = enchainer and not fermer
        # Si la skill ferme elle-même, Alexa n’envoie pas SessionEndedRequest.
        if session and not ouvert:
            terminer(profil, session)
        return repondre(texte, ouvert=ouvert, relance=False)

    try:
        session = _reference(demande, "session")
        appareil = _reference(demande, "appareil")
        attente = None
        if session and profil.get("modele_alexa"):
            # Consommer le choix avant toute exécution, même en cas d'abandon,
            # de nouvelle session, de pièce corrigée ou de commande refusée.
            attente = prendre_piece(profil, session, appareil)
            if demande.get("debut"):
                attente = None
            if attente == CHOIX_EXPIRE:
                noter("Dialogue", "Choix expiré", "Plus de 45 secondes ou horloge modifiée.", "alerte")
            elif attente:
                noter("Dialogue", "Choix de pièce retrouvé", "Même session et même appareil.", prive=attente[0])
        if demande.get("type") == "SessionEndedRequest":
            if session:
                terminer(profil, session)
                if profil.get("modele_alexa"):
                    if demande.get("raison") in ("USER_INITIATED", "ERROR"):
                        oublier_guide(profil, session, appareil,
                                      conserver_attente=demande.get("raison") == "USER_INITIATED")
                    else:
                        suspendre_guide(profil, session, appareil)
            return {"version": "1.0", "response": {}}
        reglages, piece_echo = contexte_dialogue(profil, appareil) if session else (None, None)
        enchainer = bool(reglages and reglages["enchainer"])
        if demande.get("type") == "LaunchRequest":
            return _ouvrir_dialogue(profil, session, appareil, reglages, piece_echo)
        intention = demande.get("intent") or {}
        nom = intention.get("name")
        if demande.get("type") != "IntentRequest":
            return retour("Demande non reconnue.", fermer=True)
        if nom in FERMER:
            if session and profil.get("modele_alexa"):
                oublier_guide(profil, session, appareil)
            return retour("À bientôt.", fermer=True)
        guide = prendre_guide(profil, session, appareil) if session and profil.get("modele_alexa") else None
        if session:
            prolonger(profil, session)
        signal = (lambda: signaler_lecture(enchainer)) if signaler_lecture is not None else None
        if guide is not None:
            return _guider(profil, session, appareil, guide, intention, enchainer, retour, signal)
        mot = guide_vocal.mot_guide(intention) if nom != "MusiqueIci" or intention.get("slots") else ""
        if mot == "Guide":
            if not session or not profil.get("modele_alexa"):
                return retour("Ouvrez Studio Maison après avoir synchronisé les pièces.")
            return _question_guide(profil, session, appareil, guide_vocal.commencer(profil),
                                   "Je vous guide. Un mot suffit.")
        if mot == "confirmation" and not attente:
            return retour("Aucune demande à confirmer. Dites guide-moi pour commencer.")
        if not attente and (mot.startswith("Guide") or nom == "AMAZON.RepeatIntent"):
            return repondre("Pour avancer pas à pas, dites guide-moi.", ouvert=True)
        if nom == "AMAZON.HelpIntent":
            return repondre("Pour avancer pas à pas, dites guide-moi. Sinon, dites la pièce et ce que vous voulez écouter. "
                            "Dites pause pour suspendre la musique, ou stop pour fermer la conversation.",
                            ouvert=True, relance=not enchainer)
        if not isinstance(nom, str) or nom.startswith("AMAZON."):
            if attente:
                return _demander_musique(profil, session, appareil, *attente)
            if enchainer:
                return repondre("Je n’ai pas compris la commande. Dites par exemple pause, ou quel est le titre en cours.", ouvert=True, relance=False)
            return repondre(_accueil(profil), ouvert=True, relance=not enchainer)
        if (profil.get("modele_alexa") or {}).get("version") in ("1.3", "1.4"):
            resultat = _commande_dialogue(profil, intention, piece_echo, signal, session=session,
                                          appareil=appareil, attente=attente)
            return resultat if isinstance(resultat, dict) else retour(resultat)
        # Le nom d’intention compilé détermine la pièce. Aucun champ de la
        # demande entrante ne peut désigner directement une sortie ou un groupe.
        if "pieces" in profil or "modele_alexa" in profil:
            intention, zone = resoudre(intention, zones_actives(profil))
            nom = intention["name"]
        elif nom not in NAMES:
            return repondre(_accueil(profil), ouvert=True)
        service = MusicAssistant(profil["adresse"], profil["jeton"])
        service.verifier_serveur(profil["serveur"])
        priorite_utilisateur(profil, [zone if "pieces" in profil else NAMES[nom][1]], NAMES[nom][0])
        if "pieces" in profil:
            message = commande_pieces(service, profil, intention, [zone])
        elif profil.get("natif"):
            from sendspin_pc import verifier_sortie
            natif = profil["natif"]
            verifier_sortie(natif)
            message = commande_pc(service, natif["lecteur"], profil["qobuz"], intention,
                                  client_natif=natif["client"])
        elif profil.get("lecteur"):
            message = commande_pc(service, profil["lecteur"], profil["qobuz"], intention)
        else:
            raise Refus("Associez un lecteur dans la page Pièces de Studio Maison.")
        return retour(message)
    except (Refus, ErreurPC) as erreur:
        noter("Dialogue", "Commande refusée" if isinstance(erreur, Refus) else "Échec de la commande",
              "Vérifiez la réponse du pilote.", "alerte" if isinstance(erreur, Refus) else "erreur")
        return retour(str(erreur))
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        noter("Dialogue", "Configuration invalide", niveau="erreur")
        return retour("Vérifiez la configuration sur le PC.", fermer=True)


def identifier(service):
    lecteurs = [l["player_id"] for l in service("players/all")
                if l.get("provider") == "sendspin" and l.get("available") and l.get("enabled")
                and l.get("type") == "player" and (l.get("device_info") or {}).get("model")
                in ("Web Player", "Web Browser")]
    sources = [p["instance_id"] for p in service("providers", provider_type="music")
               if p.get("domain") == "qobuz" and p.get("available")]
    if len(lecteurs) != 1 or len(sources) != 1:
        raise ErreurPC("Activez un seul lecteur Web sur le PC et une seule source Qobuz disponible.")
    return lecteurs[0], sources[0]


def connecter(adresse, skill, bureau=False):
    if not re.fullmatch(r"amzn1\.ask\.skill\.[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", skill):
        raise ErreurPC("Vérifiez l’identifiant de Studio Maison.")
    precedent = charger_profil() if (dossier_pc() / "lecteur.dpapi").exists() else {}
    if precedent.get("temporaire"):
        raise ErreurPC("Arrêtez la session Alexa avant de changer de profil.")
    serveur = MusicAssistant(adresse).verifier_serveur()
    jeton = autoriser(adresse)
    service = MusicAssistant(adresse, jeton)
    service.verifier_serveur(serveur)
    profil = dict(adresse=adresse, jeton=jeton, skill=skill, serveur=serveur)
    if precedent.get("skill") == skill:
        # Conserver uniquement les preuves du modèle du kit pour cette skill.
        # Aucun ancien lecteur ou nom de pièce n’est repris.
        for cle in ("modele_alexa", "tentative_alexa"):
            if precedent.get(cle):
                profil[cle] = precedent[cle]
    if bureau:
        # L’EXE associe ensuite la sortie native ou une enceinte réseau explicite.
        # Ne jamais retenir le navigateur d’un tiers comme destination par défaut.
        sources = [p.get("instance_id") for p in service("providers", provider_type="music")
                   if p.get("domain") == "qobuz" and p.get("available") is True]
        if (len(sources) != 1 or not isinstance(sources[0], str)
                or not re.fullmatch(r"qobuz--[a-zA-Z0-9_-]+", sources[0])):
            raise ErreurPC("Activez une seule source Qobuz disponible dans Music Assistant.")
        profil["qobuz"] = sources[0]
        # Une instance existante peut être hébergée sur un autre ordinateur.
        # Le choix est mémorisé à l'association, jamais déduit d'un échec de reprise.
        if not (dossier_pc().parents[1] / "machine.id").is_file():
            profil["serveur_externe"] = True
    else:
        profil["lecteur"], profil["qobuz"] = identifier(service)
    enregistrer_profil(profil)
    print("Music Assistant et Qobuz enregistrés pour ce profil Windows.")


def _terminer(processus):
    if processus.poll() is None:
        processus.terminate()
        try:
            processus.wait(timeout=4)
        except subprocess.TimeoutExpired:
            processus.kill()
            processus.wait()


def _verifier_arret():
    if (dossier_pc() / "arreter").exists():
        raise ErreurPC("Arrêt demandé avant la fin du démarrage.")


def _demarrer(cmd, env, motif, delai, titre, rattacher, *, journal=None):
    # Ne conserver ni l’URL du tunnel dans les journaux ni les sorties des bibliothèques.
    processus = subprocess.Popen(cmd, cwd=dossier_pc(), env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE if motif else subprocess.DEVNULL, stderr=subprocess.STDOUT,
                                 encoding="utf-8", errors="replace",
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    pret = threading.Event()
    valeurs = []

    def lire():
        for ligne in processus.stdout:
            if journal is not None and ligne.startswith(("STUDIO_EVT ", "STUDIO_FIN ")):
                evenement_relais(ligne, journal)
                continue
            m = re.search(motif, ligne, re.IGNORECASE)
            if m and not valeurs:
                valeurs.append(m[1])
                pret.set()
        pret.set()

    try:
        rattacher(processus)
        if not motif:
            # Tunnel nommé : la sonde publique identifie le relais. Ne pas dépendre
            # du format des journaux de cloudflared ni conserver leur contenu.
            return processus, None
        threading.Thread(target=lire, daemon=True).start()
        limite = time.monotonic() + delai
        while time.monotonic() < limite and not pret.wait(0.5):
            _verifier_arret()
        if not valeurs or processus.poll() is not None:
            raise ErreurPC(f"Impossible de démarrer {titre}.")
        return processus, valeurs[0]
    except BaseException:
        _terminer(processus)
        raise


class _SansRedirection(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _ouvrir_sonde(demande, timeout, marqueur):
    if marqueur:
        return build_opener(_SansRedirection).open(demande, timeout=timeout)
    return urlopen(demande, timeout=timeout)


def _refus_attendu(erreur, marqueur):
    return erreur.code == 400 and (not marqueur or (erreur.headers or {}).get("X-Studio-Sonde") == marqueur)


def verifier_route(url, marqueur=None, pont=None):
    # Une sonde sans signature doit atteindre le relais et y être rejetée.
    demande = Request(url, data=b"{}", headers={"Content-Type": "application/json"})
    precedent = None
    # Une adresse temporaire peut rester absente du DNS plus de 90 secondes.
    # La remplacer aussitôt relancerait la propagation depuis le début.
    temporaire = re.match(r"^https://[a-z0-9-]+\.trycloudflare\.com/alexa/", url)
    for essai in range(150):
        _verifier_arret()
        attente_dns = False
        if pont is not None and pont.poll() is not None:
            raise ErreurPC("Le tunnel fixe s’est arrêté. Vérifiez le jeton Cloudflare.")
        try:
            with _ouvrir_sonde(demande, 4, marqueur):
                raise ErreurPC("La route Alexa accepte une requête sans signature.")
        except HTTPError as erreur:
            erreur.close()
            if _refus_attendu(erreur, marqueur):
                return
            diagnostic = f"HTTP {erreur.code}"
        except (URLError, TimeoutError) as exc:
            raison = getattr(exc, "reason", exc)
            attente_dns = temporaire and isinstance(raison, socket.gaierror)
            diagnostic = f"{type(raison).__name__} {getattr(raison, 'errno', '')}"
        if diagnostic != precedent:
            print("Attente du tunnel.", diagnostic, flush=True)
            precedent = diagnostic
        if essai >= 44 and not attente_dns:
            break
        time.sleep(2)
    raise ErreurPC("La route HTTPS du relais ne répond pas.")


def _surveiller_tunnel(pont, relais, url, limite, supervision, marqueur=None):
    arret = dossier_pc() / "arreter"
    prochain = time.monotonic() + 60
    echecs = 0
    while (limite is None or time.monotonic() < limite) and not arret.exists():
        if pont.poll() is not None or relais.poll() is not None:
            raise ErreurPC("Connexion du relais interrompue.")
        if supervision:
            supervision.surveiller_audio()
            if time.monotonic() >= prochain:
                # Vérifier le trajet public complet sans simuler une commande de lecture.
                prochain = time.monotonic() + 60
                try:
                    demande = Request(url, data=b"{}", headers={"Content-Type": "application/json"})
                    with _ouvrir_sonde(demande, 6, marqueur):
                        raise ErreurPC("La route Alexa accepte une requête sans signature.")
                except HTTPError as exc:
                    exc.close()
                    echecs = 0 if _refus_attendu(exc, marqueur) else echecs + 1
                except (URLError, OSError):
                    echecs += 1
                if echecs >= 3:
                    raise ErreurPC("Le tunnel ne répond plus.")
        time.sleep(1)


def session(profil, duree, rattacher, supervision=None):
    if profil.get("alexa_desactivee"):
        raise ErreurPC("Réactivez la skill dans Gestion Alexa.")
    programmes = runtime_alexa() / "pc"
    node = node_pc()
    tunnel = programmes / "cloudflared.exe"
    if not node or not tunnel.is_file():
        raise ErreurPC("Node.js ou cloudflared est absent. Consultez ALEXA.md.")
    fixe = tunnel_fixe(profil)
    route = fixe["route"] if fixe else secrets.token_hex(24)
    chemin = "/alexa/" + route
    marqueur = secrets.token_hex(24) if fixe else None
    if fixe:
        base = "https://" + fixe["hote"]
    # « temporaire » désigne la destination gérée par le relais, y compris
    # lorsqu'elle a survécu à une coupure. Garder l'URL fixe chez Amazon.
    if profil.get("temporaire") and (not fixe or profil["temporaire"].get("uri") != base + chemin):
        restaurer(profil)
    if not supervision:
        service = MusicAssistant(profil["adresse"], profil["jeton"])
        service.verifier_serveur(profil["serveur"])
        lecteur = service("players/get", player_id=profil["lecteur"])
        if not lecteur or not lecteur.get("available") or lecteur.get("provider") != "sendspin":
            raise ErreurPC("Ouvrez Music Assistant dans le navigateur du PC associé.")
    if not profil.get("compte"):
        associer(profil)
    lier_dialogue(profil)
    interprete = Path(sys.executable)
    if interprete.name.lower() == "pythonw.exe":
        interprete = interprete.with_name("python.exe")
    env = dict(environnement(), STUDIO_SKILL=profil["skill"], STUDIO_PYTHON=str(interprete),
               STUDIO_SCRIPT=str(Path(__file__).resolve()), STUDIO_ROUTE=route, STUDIO_JOURNAL="1",
               NODE_PATH=str(programmes / "node_modules"), PYTHONIOENCODING="utf-8")
    if fixe:
        env["STUDIO_SONDE"] = marqueur
    relais, port = _demarrer([node, str(Path(__file__).with_name("relais_pc.js").resolve())],
                             env, r"^READY ([0-9]+)$", 12, "le relais local", rattacher, journal=profil)
    pont = None
    try:
        if fixe and port != PORT_RELAIS:
            raise ErreurPC("Vérifiez la disponibilité du port du relais fixe.")
        local = "http://127.0.0.1:" + port
        verifier_route(local + chemin, marqueur)
        noter("Relais", "Contrôle local réussi", "Les demandes non signées sont rejetées.", "ok", profil=profil)
        print("Le relais local rejette les demandes non signées.", flush=True)
        cmd = [str(tunnel), "tunnel", "--no-autoupdate", "--protocol", "http2", "--metrics", "127.0.0.1:0"]
        if fixe:
            pont, _ = _demarrer([*cmd, "run"], dict(environnement(), TUNNEL_TOKEN=fixe["jeton"]),
                                None, 0, "Cloudflare", rattacher)
            verifier_route(base + chemin, marqueur, pont)
        else:
            pont, base = _demarrer([*cmd, "--url", local], environnement(),
                                    r"(https://[a-z0-9-]+\.trycloudflare\.com)\b", 35, "Cloudflare", rattacher)
            # L'annonce du nom précède l'enregistrement DNS. Éviter la mise en cache d'un refus initial.
            for _ in range(8):
                _verifier_arret()
                time.sleep(1)
            verifier_route(base + chemin)
        _verifier_arret()
        noter("Tunnel", "Accès HTTPS vérifié", "Tunnel nommé" if fixe else "Tunnel temporaire", "ok", profil=profil)
        print("Tunnel vérifié. Association à la console de développement…", flush=True)
        cible = {"uri": base + chemin, "sslCertificateType": "Wildcard"}
        if profil.get("temporaire") != cible:
            profil["temporaire"] = cible
            enregistrer_profil(profil)
        # Le manifeste est relu, sans écriture si le point est déjà en place.
        with suivi(profil):
            changer_service(profil, cible)
        if not profil.get("compte"):
            if supervision:
                supervision.etat("attente du routage Amazon")
            associer_apres_liaison(profil)
            lier_dialogue(profil)
        if supervision:
            limite = None
            supervision.connecte()
        else:
            limite = time.monotonic() + duree * 60
            fin = time.strftime("%H h %M", time.localtime(time.time() + duree * 60))
            print(f"Studio Maison connecté jusqu’à {fin}. Dites « ouvre studio maison » dans Test.", flush=True)
        _surveiller_tunnel(pont, relais, base + chemin, limite, supervision, marqueur)
    finally:
        if pont:
            _terminer(pont)
        _terminer(relais)
        # La supervision restaure l'adresse fixe uniquement sur arrêt explicite,
        # y compris si cet arrêt survient pendant une attente de reconnexion.
        if not fixe or not supervision:
            restaurer(profil)


def _signaler_lecture(enchainer):
    # Canal privé vers le relais local. stdout reste réservé à la réponse finale.
    sys.stderr.buffer.write(b"STUDIO_LECTURE_1\n" if enchainer else b"STUDIO_LECTURE_0\n")
    sys.stderr.buffer.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--connecter", nargs=2, metavar=("IP", "SKILL_ID"))
    mode.add_argument("--requete", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--arreter", action="store_true", help="arrêter la session et restaurer le service précédent")
    mode.add_argument("--automatique", action="store_true", help="reconnecter sans limite de durée")
    mode.add_argument("--associer-lecteur", action="store_true", help="associer le lecteur Sendspin autonome")
    mode.add_argument("--minutes", type=int, help="mode Web à durée limitée, de 1 à 240 minutes")
    parser.add_argument("--sortie", help="sortie DirectSound pour --associer-lecteur")
    parser.add_argument("--bureau", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.requete:
        print(json.dumps(traiter(json.loads(sys.stdin.buffer.read(32768)), signaler_lecture=_signaler_lecture)))
        return
    if options.minutes is not None and not 1 <= options.minutes <= 240:
        parser.error("Durée attendue de 1 à 240 minutes.")
    if options.sortie and (not options.associer_lecteur or not options.sortie.startswith("portaudio:directsound:")):
        parser.error("Spécifiez une sortie DirectSound lors de l’association.")
    if os.name != "nt":
        raise ErreurPC("Ce lanceur nécessite Windows.")
    import msvcrt
    racine = dossier_pc()
    arret = racine / "arreter"
    with (racine / "session.lock").open("a+b") as verrou:
        try:
            msvcrt.locking(verrou.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            if options.arreter:
                arret.touch()
                print("Arrêt demandé. Restauration du service Amazon en cours.")
                return
            raise ErreurPC("Une session est déjà active sur ce PC.")
        arret.unlink(missing_ok=True)
        if options.arreter:
            restaurer(charger_profil())
            print("Aucune session en cours.")
        elif options.connecter:
            connecter(*options.connecter, bureau=options.bureau)
        else:
            from processus_pc import groupe_processus
            profil = charger_profil()
            with groupe_processus() as rattacher:
                if options.associer_lecteur:
                    from sendspin_pc import SORTIE, associer_lecteur
                    associer_lecteur(profil, options.sortie or SORTIE, rattacher)
                    print("Lecteur Sendspin autonome associé.")
                elif "pieces" in profil and not profil["pieces"]:
                    raise ErreurPC("Associez un lecteur à une pièce dans Studio Maison.")
                elif options.automatique or ((profil.get("natif") or profil.get("pieces")) and options.minutes is None):
                    from surveillance_pc import Surveillance
                    Surveillance(profil, rattacher).executer(session)
                elif profil.get("natif") or profil.get("pieces") or not profil.get("lecteur"):
                    raise ErreurPC("Associez une sortie dans Studio Maison et lancez sans --minutes.")
                else:
                    session(profil, options.minutes or 120, rattacher)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Session terminée.")
    except ErreurPC as exc:
        sys.exit(str(exc))
    except (OSError, KeyError, TypeError, IndexError, ValueError):
        sys.exit("Configuration du lecteur indisponible. Consultez ALEXA.md.")
