using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using static StudioMaison.V;

namespace StudioMaison
{
    internal sealed partial class Bureau
    {
        private UIElement TestVocal(FrameworkElement configuration,List<CheckBox> pieces){
            var introduction=T("",14,Gris);
            var progression=new ProgressBar{Minimum=0,Maximum=1,Height=5,Foreground=B(Vert),Background=B(Menthe),BorderThickness=new Thickness(0)};
            AutomationProperties.SetName(progression,"Progression du test Alexa");
            var statut=T("",15,Encre,600);
            AutomationProperties.SetLiveSetting(statut,AutomationLiveSetting.Polite);
            var detail=T("",13,Gris);
            var lignes=P();
            var defiler=new ScrollViewer{Content=lignes,MaxHeight=276,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,
                HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled};
            var resultats=new List<Etat>();
            bool actif=false,interrompre=false,fermeture=false,ecartsSeuls=false;
            int total=0,ecarts=0,local=0;
            Button filtre=null,ouvrir=null,lancer=null,arreter=null;
            filtre=Lien("Voir les écarts",()=>{ecartsSeuls=!ecartsSeuls;AfficherLignes();},"search");
            var bilanTest=P(Filet(),Duo(statut,filtre),Trou(0,7),progression,Trou(0,6),detail,defiler);
            bilanTest.Visibility=Visibility.Collapsed;
            var exemples=P();
            exemples.Visibility=Visibility.Collapsed;
            string guideAffiche=null;
            foreach(var piece in pieces){
                piece.Checked+=(s,e)=>ActualiserGuide();
                piece.Unchecked+=(s,e)=>ActualiserGuide();
            }
            ouvrir=Lien("Voir les exemples",()=>MontrerExemples(exemples.Visibility!=Visibility.Visible),"book");
            ouvrir.HorizontalAlignment=HorizontalAlignment.Left;
            lancer=Bouton("Tester les phrases",()=>_=Tester(),true,"pulse");
            arreter=Bouton("Interrompre",()=>{
                interrompre=true;
                statut.Text="Arrêt demandé";
                detail.Text="La requête en cours va se terminer. Aucune autre phrase ne sera envoyée.";
                ActualiserTest();
            },false,"stop");
            var carte=Boite(P(Duo(P(T("Test de reconnaissance",19,Encre,650),Trou(0,5),introduction),
                P(lancer,arreter)),Trou(0,6),ouvrir,exemples,bilanTest));
            carte.Unloaded+=(s,e)=>{fermeture=true;interrompre=true;};
            actualiserVue+=ActualiserTest;

            void ActualiserTest(){
                bool pret=etat.Oui("profil")&&etat.Oui("modele_actuel");
                introduction.Text=pret?
                    "Amazon analyse les phrases écrites des pièces synchronisées, sans micro ni musique.":
                    "Synchronisez vos pièces et vos raccourcis pour vérifier les phrases chez Amazon sans lancer de musique.";
                lancer.IsEnabled=pret&&!actif;
                lancer.Visibility=actif?Visibility.Collapsed:Visibility.Visible;
                arreter.Visibility=actif?Visibility.Visible:Visibility.Collapsed;
                arreter.IsEnabled=actif&&!interrompre;
                configuration.IsEnabled=!actif;
                ouvrir.IsEnabled=!actif;
                ActualiserGuide();
            }
            void MontrerExemples(bool montrer){
                exemples.Children.Clear();
                guideAffiche=null;
                exemples.Visibility=montrer?Visibility.Visible:Visibility.Collapsed;
                string texte=montrer?"Masquer les exemples":"Voir les exemples";
                ouvrir.Content=H(I("book",17),Trou(9),Ligne(texte,14,Vert,600));
                AutomationProperties.SetName(ouvrir,texte);
                ActualiserGuide();
            }
            void ActualiserGuide(){
                if(exemples.Visibility!=Visibility.Visible)return;
                var actives=etat.Liste("zones_alexa").OfType<string>().ToArray();
                bool pret=actives.Length>0&&etat.Oui("modele_actuel")&&!etat.Oui("actualiser_modele")&&
                    actives.SequenceEqual(pieces.Where(c=>c.IsChecked==true).Select(c=>(string)c.Tag));
                // Ne pas perdre le thème choisi à chaque actualisation du foyer.
                bool automatique=etat.TryGetValue("conversation",out var options)&&options is IDictionary<string,object> d&&new Etat(d).Oui("pas_a_pas");
                string cle=pret?automatique+"\n"+String.Join("\n",actives):"";
                if(guideAffiche==cle)return;
                guideAffiche=cle;
                exemples.Children.Clear();
                exemples.Children.Add(pret?ExemplesVocaux(automatique):Aide(
                    "Cochez vos pièces, arrêtez le relais et synchronisez la sélection pour afficher les exemples adaptés. " +
                    "Avant la synchronisation, évitez de dire un nom de pièce seul.",true));
            }
            void AfficherLignes(){
                lignes.Children.Clear();
                foreach(var r in resultats.Where(r=>!ecartsSeuls||!r.Oui("conforme")))
                    lignes.Children.Add(LigneVocale(r));
                filtre.Visibility=ecarts>0?Visibility.Visible:Visibility.Collapsed;
                string nom=ecartsSeuls?"Toutes les phrases":"Voir les écarts";
                filtre.Content=H(I("search",16),Trou(7),Ligne(nom,14,Vert,600));
                AutomationProperties.SetName(filtre,nom);
                defiler.ScrollToTop();
            }
            void Terminer(string titre,string message,bool alerte){
                statut.Text=titre;
                statut.Foreground=B(alerte?"#874416":Vert);
                progression.Foreground=B(alerte?"#BA692B":Vert);
                progression.IsIndeterminate=false;
                detail.Text=message;
                ecartsSeuls=ecarts>0;
                AfficherLignes();
            }
            async Task Tester(){
                if(actif||occupe||fermeture||!etat.Oui("modele_actuel"))return;
                actif=true;interrompre=false;ecartsSeuls=false;
                resultats.Clear();total=ecarts=local=0;
                MontrerExemples(false);AfficherLignes();ActualiserTest();
                bilanTest.Visibility=Visibility.Visible;
                statut.Foreground=B(Encre);statut.Text="Vérification du modèle français…";
                detail.Text="Lecture de la version compilée de Studio Maison chez Amazon.";
                progression.Value=0;progression.Foreground=B(Vert);progression.IsIndeterminate=true;
                try{
                    var plan=await service.Appel("preparer_voix",null,210);
                    if(fermeture)return;
                    string version=plan.Lire("version");
                    total=(int)plan.Nombre("total");local=(int)plan.Nombre("local");
                    if(!plan.Oui("ok")||total<=0||version.Length==0){
                        Terminer("Test indisponible",plan.Lire("message").Length>0?plan.Lire("message"):
                            "Vérifiez votre connexion Amazon et la compilation de la skill.",true);
                        return;
                    }
                    progression.IsIndeterminate=false;progression.Maximum=total;
                    for(int index=0;index<total&&!interrompre;index++){
                        statut.Text="Phrase "+(index+1)+" sur "+total+"  ·  "+ecarts+(ecarts<=1?" écart":" écarts");
                        detail.Text=local+" commandes vérifiées localement. "+(index==total-1?
                            "Dernière phrase et confirmation de la version Amazon…":"Analyse des phrases par Amazon…");
                        var r=await service.Appel("tester_voix",new {version,index},index==total-1?210:50);
                        if(fermeture)return;
                        if(!r.Oui("ok")||r.Nombre("index",-1)!=index||r.Nombre("total")!=total||
                            !r.ContainsKey("conforme")||r.Lire("phrase").Length==0){
                            Terminer("Test incomplet  ·  "+resultats.Count+" sur "+total,
                                r.Lire("message").Length>0?r.Lire("message"):"Réponse indisponible. Relancez le test.",true);
                            return;
                        }
                        resultats.Add(r);progression.Value=resultats.Count;
                        if(!r.Oui("conforme")){ecarts++;filtre.Visibility=Visibility.Visible;}
                        if(!ecartsSeuls||!r.Oui("conforme"))lignes.Children.Insert(0,LigneVocale(r));
                    }
                    if(interrompre&&resultats.Count<total){
                        Terminer("Test interrompu  ·  "+resultats.Count+" sur "+total,
                            "Résultats partiels. Relancez le test pour vérifier l’ensemble du modèle.",true);
                    }else{
                        Terminer((total-ecarts)+(total-ecarts<=1?" phrase reconnue sur ":" phrases reconnues sur ")+total,
                            ecarts>0?"Vérifiez les écarts avant d’utiliser ces phrases à la voix.":
                            "Les commandes et les paramètres correspondent aux exemples testés. Essayez ensuite votre Echo à faible volume.",ecarts>0);
                    }
                }catch(Exception){
                    if(!fermeture)Terminer("Test incomplet","Impossible de poursuivre. Vérifiez la connexion Amazon et réessayez.",true);
                }finally{
                    actif=false;
                    if(!fermeture)ActualiserTest();
                }
            }
            return carte;
        }

        private static FrameworkElement LigneVocale(Etat r){
            bool bon=r.Oui("conforme");
            var contenu=P(T("« "+r.Lire("phrase")+" »",14,Encre,600));
            if(bon)contenu.Children.Add(T("Reconnu · "+r.Lire("observe"),13,Vert));
            else{
                string resultat=r.Lire("classe")=="refus"?"Non reconnu":"Confusion";
                contenu.Children.Add(T(resultat+"  ·  Attendu — "+r.Lire("attendu"),13,"#874416",600));
                contenu.Children.Add(T("Réponse d’Alexa — "+r.Lire("observe"),13,Gris));
                if(r.Lire("conseil").Length>0)contenu.Children.Add(T(r.Lire("conseil"),13,Encre,500));
            }
            var ligne=Colonnes(30,11,-1);
            Placer(ligne,bon?Badge("check",30):Badge("info",30,"#FFE5D3","#874416"));
            Placer(ligne,contenu,2);
            var bloc=Boite(ligne,bon?"#F2F9F6":"#FFF5EA",9,12,false);
            bloc.Margin=M(0,9,5,0);
            return bloc;
        }

        private UIElement ExemplesVocaux(bool automatique){
            var exemples=etat.Liste("exemples_commandes").OfType<IDictionary<string,object>>().Select(e=>new Etat(e)).ToArray();
            var guide=GuideActions(automatique);
            if(exemples.Length==0)return P(guide,Trou(0,12),Aide("Actualisez le foyer pour retrouver les exemples de vos pièces.",true));
            var theme=Liste("Thème des exemples");
            theme.Width=216;
            var lignes=P();
            var groupes=exemples.GroupBy(ex=>ex.Lire("groupe")).ToArray();
            theme.ItemsSource=groupes.Select(g=>g.Key).ToArray();
            theme.SelectionChanged+=(s,e)=>{
                lignes.Children.Clear();
                if(theme.SelectedIndex<0)return;
                foreach(var ex in groupes[theme.SelectedIndex]){
                    var ligne=Colonnes(-2,14,-4);
                    Placer(ligne,T(ex.Lire("action"),15,Encre,600));
                    Placer(ligne,T("« "+ex.Lire("phrase")+" »",15,Gris),2);
                    ligne.Margin=M(0,11);lignes.Children.Add(ligne);
                }
            };
            theme.SelectedIndex=0;
            return P(guide,Trou(0,17),Duo(T("Commandes directes par thème",17,Encre,650),theme),
                Trou(0,6),T("Sans le guide, donnez une seule consigne à la fois et attendez la réponse d’Alexa.",14,Gris),
                lignes,Filet(),Lien("Ouvrir les logs",()=>Aller(14),"logs"));
        }

        private UIElement GuideActions(bool automatique){
            UIElement EtapeVoix(int numero,string nom,string aide){
                var ligne=Colonnes(30,12,-1);
                var chiffre=T(numero.ToString(),16,Vert,650);
                chiffre.HorizontalAlignment=HorizontalAlignment.Center;
                var rond=Boite(chiffre,"#D7F1E8",15,0,false);
                rond.Height=30;rond.VerticalAlignment=VerticalAlignment.Top;
                Placer(ligne,rond);
                Placer(ligne,P(T(nom,16,Encre,650),Trou(0,2),T(aide,15,"#354F49")),2);
                ligne.Margin=M(0,13);
                return ligne;
            }
            var choix=new WrapPanel();
            var etapes=P();
            AutomationProperties.SetLiveSetting(etapes,AutomationLiveSetting.Polite);
            void ActionGuide(string libelle,string action,string precision=null){
                Button bouton=null;
                void Montrer(){
                    foreach(Button b in choix.Children)SelectionConversation(b,b==bouton);
                    etapes.Children.Clear();
                    etapes.Children.Add(EtapeVoix(2,libelle,action));
                    if(precision!=null)etapes.Children.Add(EtapeVoix(3,"Préciser votre choix",precision));
                    etapes.Children.Add(EtapeVoix(precision==null?3:4,"Confirmer ou corriger",
                        "Après le résumé, dites « oui » pour confirmer, « non » pour corriger ou « stop » pour quitter."));
                }
                bouton=Bouton(libelle,Montrer);
                bouton.Padding=M(12,7,12,7);
                bouton.Margin=M(0,0,8,5);
                bouton.FontSize=15;
                AutomationProperties.SetHelpText(bouton,"Afficher les étapes sans modifier la lecture.");
                choix.Children.Add(bouton);
                if(choix.Children.Count==1)Montrer();
            }
            ActionGuide("Écouter",
                "Dites « écouter ». Attendez, puis dites « titre », « artiste », « album » ou « playlist ».",
                "Donnez le nom en entier ou par morceaux. Pour ajouter un mot, dites « suite ». Attendez la question avant de dire le mot suivant.");
            ActionGuide("Contrôler la lecture",
                "Dites « pause » pour suspendre la musique ou « reprendre » pour continuer une lecture en pause. Pour l’arrêter, dites « arrête la musique ».");
            ActionGuide("Volume",
                "Dites « volume ». Attendez la question d’Alexa avant de donner un nombre.",
                "Indiquez le niveau souhaité en pourcentage. Commencez bas et respectez le plafond de la pièce.");
            ActionGuide("Changer de titre",
                "Dites « suivant » pour passer au prochain morceau ou « précédent » pour revenir au morceau d’avant.");
            var guide=Boite(P(
                Duo(T("Premiers pas à la voix",20,Encre,700),
                    Lien("Fiche à imprimer",()=>Ouvrir(service.Chemin(@"output\pdf\Studio-Maison-Pas-a-pas.pdf")),"book")),
                T(automatique?"Dites « Alexa, ouvre Studio Maison ». Le guide démarre automatiquement.":
                    "Dites « Alexa, ouvre Studio Maison ». À sa réponse, dites « guide-moi ».",16,Encre),
                Trou(0,9),Duo(T("Choisissez une action pour voir les étapes",15,Vert,600),
                    Lien("Régler le mode pas à pas",()=>Aller(8),"settings")),Trou(0,5),choix,
                EtapeVoix(1,"Choisir la pièce","Dites son nom si Alexa le demande. Si elle l’annonce déjà, attendez la question suivante."),
                etapes,
                Filet(),T("Besoin de temps ?",16,Encre,650),Trou(0,4),
                T("Dites « répète » pour réécouter, « retour » pour revenir en arrière ou « recommence » pour repartir du début.",15,"#354F49"),
                Trou(0,5),T("Dites « attends » pour faire une pause. Rouvrez Studio Maison sur le même Echo dans les 5 minutes. S’il est reconnu, répondez « oui » à « Continuer le guide ? » pour retrouver la question.",15,"#354F49")),
                "#F1F8F5",11,16,false);
            AutomationProperties.SetName(guide,"Guide des actions vocales");
            return guide;
        }
    }
}
