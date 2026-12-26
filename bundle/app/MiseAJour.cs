using System;
using System.IO;
using System.Net.Http;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using static StudioMaison.V;

namespace StudioMaison
{
    internal sealed partial class Bureau
    {
        private static readonly Version VersionLocale=typeof(Program).Assembly.GetName().Version;
        private Distribution offre;
        private CancellationTokenSource operationMaj;
        private string fichierMaj, messageMaj;
        private bool erreurMaj,installationMaj;
        private int avancementMaj=-1;
        private bool MiseAJourDisponible => offre!=null&&offre.Version>VersionLocale;

        private bool VerificationAutomatique() {
            try {
                Distribution.VerifierDossier(Distribution.Dossier);
                return !File.Exists(Path.Combine(Distribution.Dossier,"manuel"));
            } catch {return false;}
        }

        private void ReglerVerification(CheckBox choix) {
            try {
                string dossier=Distribution.Dossier;
                Distribution.VerifierDossier(dossier);
                Directory.CreateDirectory(dossier);
                Distribution.VerifierDossier(dossier);
                string marque=Path.Combine(dossier,"manuel");
                if(choix.IsChecked==true)File.Delete(marque);
                else using(File.Open(marque,FileMode.CreateNew,FileAccess.Write,FileShare.None)){}
            } catch {
                choix.IsChecked=VerificationAutomatique();
                Afficher("Windows n’a pas pu enregistrer votre préférence de mise à jour.",true);
            }
        }

        private UIElement MiseAJour() {
            var statut=T("",19,Encre,650);
            var precision=T("",14,Gris);
            var progression=new ProgressBar{Minimum=0,Maximum=100,Height=6,Foreground=B(Vert),Background=B(Menthe),
                BorderThickness=new Thickness(0),Margin=M(0,14)};
            var verifier=Bouton("Vérifier maintenant",async()=>await VerifierMiseAJour(true),false,"refresh");
            var charger=Bouton("Télécharger",async()=>await TelechargerMiseAJour(),true,"install");
            var annuler=Bouton("Annuler",()=>operationMaj?.Cancel());
            var installer=Bouton("Installer et redémarrer",async()=>await ConfirmerMiseAJour(),true,"install");
            var retirer=Bouton("Supprimer le téléchargement",()=>{
                Distribution.Nettoyer(fichierMaj);
                erreurMaj=File.Exists(fichierMaj);
                if(!erreurMaj)fichierMaj=null;
                messageMaj=erreurMaj?"Le fichier est utilisé par Windows. Réessayez dans quelques instants.":
                    "Téléchargement supprimé. La version installée reste disponible.";
                ActualiserMiseAJour();
            });
            var notes=Lien("Notes de version",()=>Ouvrir(offre.Page));
            var auto=new CheckBox{Content="Vérifier automatiquement au démarrage",IsChecked=VerificationAutomatique(),
                Foreground=B(Encre),FontSize=15,VerticalContentAlignment=VerticalAlignment.Center};
            auto.Click+=(s,e)=>ReglerVerification(auto);
            actualiserVue+=()=>{
                bool actif=operationMaj!=null,charge=avancementMaj>=0,pret=fichierMaj!=null;
                statut.Text=installationMaj?"Préparation de l’installation…":
                    actif?(charge?(avancementMaj<100?"Téléchargement en cours · "+avancementMaj+" %":"Vérification du fichier…"):"Recherche en cours…"):
                    pret?"Installation prête":MiseAJourDisponible?"Version "+offre.Version.ToString(3)+" disponible":
                    offre==null?"Rechercher une mise à jour":"Studio Maison est à jour";
                precision.Text=messageMaj??"Consultez la dernière version stable publiée sur GitHub pour Windows 64 bits.";
                precision.Foreground=B(erreurMaj?"#863D14":Gris);
                progression.Visibility=actif?Visibility.Visible:Visibility.Collapsed;
                progression.IsIndeterminate=!charge||avancementMaj==100;
                progression.Value=Math.Max(0,avancementMaj);
                annuler.Visibility=actif?Visibility.Visible:Visibility.Collapsed;
                verifier.Visibility=actif||installationMaj||pret?Visibility.Collapsed:Visibility.Visible;
                charger.Visibility=!actif&&!pret&&MiseAJourDisponible&&!installationMaj?Visibility.Visible:Visibility.Collapsed;
                installer.Visibility=!actif&&pret?Visibility.Visible:Visibility.Collapsed;
                retirer.Visibility=installer.Visibility;
                notes.Visibility=offre!=null?Visibility.Visible:Visibility.Collapsed;
            };
            return P(Boite(P(Duo(P(statut,Trou(0,6),precision),Badge("refresh",44)),progression,Trou(0,16),
                    Commandes(installer,retirer,charger,verifier,annuler,notes),Filet(),
                    H(I("pc",19),Trou(10),T("Version installée · "+VersionLocale.ToString(3)+" · Windows x64",14,Gris)))),
                Trou(0,16),Boite(P(auto,Trou(0,8),
                    T("Au lancement, Studio Maison consulte GitHub sans transmettre les réglages ni les identifiants du foyer. Vous choisissez quand télécharger et installer.",14,Gris),
                    Filet(),Presentation("install","Avant l’installation",
                        "Studio Maison vérifie la version et les empreintes SHA-256 du programme. L’EXE ne porte pas de signature d’éditeur Windows."))));
        }

        private void ActualiserMiseAJour() {
            if(!ferme&&vue==13)actualiserVue();
        }

        private void AnnulerMiseAJour() {
            operationMaj?.Cancel();
            Distribution.Nettoyer(fichierMaj);
            fichierMaj=null;
        }

        private Task VerifierMiseAJour(bool manuel=false) {
            if(!manuel&&!VerificationAutomatique())return Task.CompletedTask;
            return ExecuterMiseAJour(false);
        }

        private Task TelechargerMiseAJour() => ExecuterMiseAJour(true);

        private async Task ExecuterMiseAJour(bool telecharger) {
            if(ferme||operationMaj!=null||installationMaj||fichierMaj!=null||(telecharger&&!MiseAJourDisponible))return;
            using(var operation=new CancellationTokenSource()) {
                operationMaj=operation;
                avancementMaj=telecharger?0:-1;
                erreurMaj=false;
                messageMaj=telecharger?"Le programme sera vérifié avant toute installation.":"Consultation du dépôt officiel sur GitHub.";
                ActualiserMiseAJour();
                try {
                    if(telecharger) {
                        var progression=new Progress<int>(p=>{
                            if(operationMaj!=operation)return;
                            avancementMaj=p;ActualiserMiseAJour();
                        });
                        string chemin=await Task.Run(()=>offre.TelechargerAsync(progression,operation.Token));
                        if(ferme||operation.IsCancellationRequested) {
                            Distribution.Nettoyer(chemin);
                            operation.Token.ThrowIfCancellationRequested();
                            return;
                        }
                        fichierMaj=chemin;
                        messageMaj="Version "+offre.Version.ToString(3)+" vérifiée. Le téléchargement sera supprimé si vous fermez l’application.";
                    } else {
                        offre=null;
                        var derniere=await Task.Run(()=>Distribution.DerniereAsync(operation.Token));
                        operation.Token.ThrowIfCancellationRequested();
                        offre=derniere;
                        messageMaj=MiseAJourDisponible?"Téléchargement de "+(offre.Taille/1048576d).ToString("N1")+" Mio pour Windows x64.":
                            "Dernière version stable publiée sur GitHub · "+offre.Version.ToString(3);
                    }
                } catch(Exception ex) {
                    erreurMaj=!operation.IsCancellationRequested;
                    messageMaj=!erreurMaj?"Opération annulée.":
                        ex is InvalidDataException?"La publication ou le fichier ne correspond pas à la version attendue. Installation bloquée.":
                        ex is UnauthorizedAccessException?"Windows refuse l’écriture dans le dossier des mises à jour.":
                        ex is HttpRequestException||ex is OperationCanceledException?"GitHub est indisponible. Vérifiez la connexion et réessayez.":
                        "Opération interrompue. Vérifiez la connexion et l’espace disque, puis réessayez.";
                } finally {
                    operationMaj=null;
                    if(!ferme){ColorerMenu();ActualiserMiseAJour();}
                }
            }
        }

        private async Task ConfirmerMiseAJour() {
            if(occupe||installationMaj||operationMaj!=null||!MiseAJourDisponible||fichierMaj==null)return;
            if(!Confirmer("Installer Studio Maison "+offre.Version.ToString(3)+" et redémarrer l’application ?\n\n"+
                "Les commandes Alexa seront indisponibles pendant la mise à jour. Le relais de ce PC sera relancé s’il était actif. Vos réglages seront conservés."))return;
            string chemin=fichierMaj;
            fichierMaj=null;
            installationMaj=true;
            ActualiserMiseAJour();
            try {await InstallerMiseAJour(chemin,offre.Empreinte,offre.Version);}
            catch(InvalidOperationException ex) {
                fichierMaj=chemin;
                messageMaj=ex.Message;
                erreurMaj=true;
            }
            catch {
                Distribution.Nettoyer(chemin);
                messageMaj="L’installation n’a pas pu démarrer. Vérifiez le relais et réessayez.";
                erreurMaj=true;
            } finally {installationMaj=false;ActualiserMiseAJour();}
        }

        private async Task InstallerMiseAJour(string chemin,string sha256,Version version) {
            occupe=true;surface.IsEnabled=false;actualiser.IsEnabled=false;
            try {await Relance.Installer(service,chemin,sha256,version);}
            finally {occupe=false;surface.IsEnabled=true;actualiser.IsEnabled=true;}
            Close();
        }
    }
}
