using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;
using Microsoft.Win32;
using static StudioMaison.V;

namespace StudioMaison
{
    internal sealed partial class Bureau
    {
        private JournalVue journal;
        private UIElement Logs() {
            journal=new JournalVue(this);
            return journal.Afficher();
        }
        private void FermerLogs() {
            journal?.Fermer();
            journal=null;
        }

        // Les valeurs privées ne sont utilisées que pour l'affichage local et la recherche.
        private sealed class Trace
        {
            public long Id {get;}
            public string Date {get;}
            public string Heure => Date.Length>=23?Date.Substring(11,12):Date;
            public string Tour {get;}
            public string Session {get;}
            public string Niveau {get;}
            public string Source {get;}
            public string Titre {get;}
            public string Detail {get;}
            public string Prive {get;}
            public string Code {get;}
            public string Duree {get;}
            public bool Incident => Niveau=="erreur"||Niveau=="alerte";
            public string Couleur => Niveau=="erreur"?"#B83B20":Niveau=="alerte"?"#A45A0D":Niveau=="ok"?"#007958":"#46688D";
            public string Encre => Incident?Couleur:V.Encre;
            public Visibility AvecDetail => Detail==""?Visibility.Collapsed:Visibility.Visible;
            public Visibility AvecPrive => Prive==""?Visibility.Collapsed:Visibility.Visible;
            public Trace(Etat ligne) {
                Id=(long)ligne.Nombre("id");
                Date=ligne.Lire("date").Replace('T',' ');Session=ligne.Lire("session");Tour=ligne.Lire("tour");
                Source=ligne.Lire("source");Niveau=ligne.Lire("niveau");Titre=ligne.Lire("titre");
                Detail=ligne.Lire("detail");Prive=ligne.Lire("prive");
                Code=ligne.ContainsKey("code")?"HTTP "+ligne.Lire("code"):"";
                Duree=ligne.ContainsKey("duree_ms")?ligne.Lire("duree_ms")+" ms":"";
            }
            public string Technique(string session) {
                return String.Join(" | ",new[]{Date,Niveau,Source,Titre,Detail,Code,Duree,
                    session==""?"":"Session "+session,Tour==""?"":"Échange "+Tour}.Where(x=>x!=""));
            }
            public override string ToString()=>Heure+" "+Source+" "+Titre+" "+Detail;
        }

        private sealed class JournalVue
        {
            private readonly Bureau app;
            private readonly DispatcherTimer timer=new DispatcherTimer {Interval=TimeSpan.FromSeconds(2)};
            private readonly List<Trace> lignes=new List<Trace>();
            private readonly Dictionary<string,string> sessions=new Dictionary<string,string>();
            private readonly TextBox recherche=Champ("Rechercher dans les logs");
            private readonly ComboBox source=Liste("Source des logs"),filtre=Liste("Type d’événements");
            private readonly ListBox liste=new ListBox {BorderThickness=new Thickness(0),Background=Brushes.White,
                HorizontalContentAlignment=HorizontalAlignment.Stretch,MinHeight=210,Padding=new Thickness(0)};
            private readonly TextBlock vide=T("Ouverture du journal…",14,Gris);
            private readonly TextBlock statut=T("En direct",14,Vert,650),nombre=Ligne("",13,Gris);
            private readonly TextBlock mode=T("",14,Encre,600),aide=T("",13,Gris);
            private readonly TextBlock selection=Ligne("",13,Gris);
            private readonly Button suspendre,exporter,effacer,details,isoler;
            private readonly Border signal;
            private string cle="",session="",tour="",erreur="";
            private long dernier;
            private int ignores;
            private DateTime fin;
            private bool lecture,pause,ferme,modification;
            private Trace[] visibles=Array.Empty<Trace>();
            internal JournalVue(Bureau bureau) {
                app=bureau;
                signal=Boite(statut,Menthe,9,10,false);
                suspendre=Bouton("Figer",Figer);
                suspendre.ToolTip="Suspendre l’affichage. La collecte continue sur le PC.";
                exporter=Bouton("Exporter",Exporter,false,"install");
                exporter.ToolTip="Enregistrer les lignes filtrées sans les textes privés";
                effacer=Bouton("Effacer",async()=>await Modifier("effacer"));
                details=Bouton("Détails 30 min",async()=>await Modifier(Detaille?"arreter":"activer"),true);
                isoler=Bouton("Isoler l’échange",Isoler);
                timer.Tick+=async(s,e)=>{
                    if(!pause&&app.WindowState!=WindowState.Minimized)await Lire();
                    else Actualiser();
                };
            }
            private bool Detaille => fin>DateTime.UtcNow;
            private bool Isole => session!=""||tour!="";
            private bool Associe => app.etat.Oui("profil")&&app.etat.Lire("cle_logs")!="";
            private static void Libelle(Button bouton,string texte) {
                bouton.Content=texte;AutomationProperties.SetName(bouton,texte);
            }
            internal UIElement Afficher() {
                source.ItemsSource=new[]{"Toutes les sources","Alexa","Dialogue","Relais","Music Assistant",
                    "Qobuz","Sendspin","Tunnel","Home Assistant","Micro","Windows","Audio"};
                filtre.ItemsSource=new[]{"Tous les événements","Alertes et erreurs","Conversation","Appels API"};
                source.SelectedIndex=filtre.SelectedIndex=0;
                source.SelectionChanged+=(s,e)=>Filtrer();
                filtre.SelectionChanged+=(s,e)=>Filtrer();
                recherche.TextChanged+=(s,e)=>Filtrer();
                var outils=Colonnes(-1,12,-.88,12,-.93);
                Placer(outils,Etiquette("Recherche",recherche));
                Placer(outils,Etiquette("Source",source),2);
                Placer(outils,Etiquette("Afficher",filtre),4);
                AutomationProperties.SetName(liste,"Événements du foyer");
                liste.ItemTemplate=(DataTemplate)app.FindResource("TraceLocale");
                liste.SelectionChanged+=(s,e)=>Selectionner();
                ScrollViewer.SetHorizontalScrollBarVisibility(liste,ScrollBarVisibility.Disabled);
                ScrollViewer.SetVerticalScrollBarVisibility(liste,ScrollBarVisibility.Auto);
                VirtualizingPanel.SetIsVirtualizing(liste,true);
                VirtualizingPanel.SetVirtualizationMode(liste,VirtualizationMode.Recycling);
                var panneau=new Grid();
                panneau.Children.Add(liste);
                vide.HorizontalAlignment=HorizontalAlignment.Center;vide.TextAlignment=TextAlignment.Center;
                vide.Margin=new Thickness(22);panneau.Children.Add(vide);
                var bar=Duo(H(signal,Trou(12),nombre),H(suspendre,Trou(8),exporter,Trou(8),effacer));
                var entete=Colonnes(101,132,-1,88);
                Placer(entete,T("Heure locale",12,Gris,600));Placer(entete,T("Service",12,Gris,600),1);
                Placer(entete,T("Événement",12,Gris,600),2);Placer(entete,T("Durée",12,Gris,600),3);
                var bandeau=Boite(entete,"#F0F6F4",6,8,false);
                var conteneur=Boite(P(bar,Trou(0,12),outils,Trou(0,15),bandeau,panneau,Trou(0,8),
                    Duo(selection,isoler)),interieur:16);
                var donnees=Boite(Duo(P(mode,Trou(0,4),aide),details),interieur:15);
                var bas=T("Sur ce PC uniquement · 1 000 événements maximum · 24 h. L’export exclut les textes privés. Aucun son enregistré.",12,Gris);
                app.SizeChanged+=Taille;
                Dimensionner();
                app.actualiserVue+=Actualiser;
                timer.Start();
                Actualiser();
                _=Lire();
                return P(donnees,Trou(0,12),conteneur,Trou(0,10),bas);
            }
            private void Dimensionner(){liste.Height=Math.Max(210,app.ActualHeight-536);}
            private void Taille(object s,SizeChangedEventArgs e)=>Dimensionner();
            internal void Fermer() {
                ferme=true;timer.Stop();app.SizeChanged-=Taille;
                lignes.Clear();visibles=Array.Empty<Trace>();liste.ItemsSource=null;
            }
            private void Figer() {
                pause=!pause;Actualiser();
                if(!pause)_=Lire();
            }
            private void EffacerMemoire(){
                lignes.Clear();sessions.Clear();cle=session=tour=erreur="";dernier=0;ignores=0;fin=DateTime.MinValue;pause=false;
                visibles=Array.Empty<Trace>();liste.ItemsSource=null;recherche.Clear();
            }
            private void Actualiser() {
                if(ferme)return;
                if(cle!=""&&cle!=app.etat.Lire("cle_logs")){EffacerMemoire();Filtrer();}
                bool pret=Associe&&cle!="";
                statut.Text=!Associe?"Hors ligne":erreur!=""?"Indisponible":pause?"Affichage figé":!pret?"Ouverture…":"En direct";
                statut.ToolTip=erreur==""?null:erreur;
                statut.Foreground=B(erreur!=""?"#863D14":Vert);
                signal.Background=B(erreur!=""?"#FFE9D9":!Associe||pause?"#F0F3F3":Menthe);
                nombre.Text=erreur!=""?"Nouvel essai automatique":visibles.Length+" / "+lignes.Count+" lignes"+(ignores>0?" · "+ignores+" illisibles":"");
                Libelle(suspendre,pause?"Reprendre":"Figer");
                Libelle(details,Detaille?"Arrêter les détails":"Détails 30 min");
                var restant=fin-DateTime.UtcNow;
                mode.Text=Detaille?"Détails activés · "+Math.Max(1,(int)Math.Ceiling(restant.TotalMinutes))+" min restantes":"Journal technique";
                aide.Text=Detaille?"Les paramètres compris et les réponses sont conservés localement.":"Activez les détails pour lire les mots transmis par Alexa et les réponses de Studio Maison.";
                if(!Associe){vide.Text="Associez votre foyer pour utiliser les logs.";vide.Visibility=Visibility.Visible;}
                details.IsEnabled=pret&&!modification&&erreur=="";
                suspendre.IsEnabled=pret&&!modification;
                effacer.IsEnabled=pret&&!modification&&(lignes.Count>0||Detaille||ignores>0);
                exporter.IsEnabled=pret&&!modification&&visibles.Length>0;
                Selectionner();
            }
            private async Task Modifier(string operation) {
                if(modification||ferme||cle=="")return;
                string foyer=cle;
                if(operation=="activer"&&!app.Confirmer("Pendant 30 minutes, conserver les paramètres reconnus, les noms de pièces, les recherches et les réponses sur ce PC ? Ces textes peuvent être personnels. Ils resteront visibles dans les logs jusqu’à leur effacement ou expiration. Aucun son n’est enregistré."))return;
                if(operation=="effacer"&&!app.Confirmer("Effacer tous les logs de ce foyer et arrêter la capture détaillée ? Cette action est définitive, y compris pour les lignes masquées par les filtres."))return;
                modification=true;Actualiser();
                try {
                    while(lecture&&!ferme)await Task.Delay(60);
                    if(ferme||cle!=foyer||cle!=app.etat.Lire("cle_logs"))return;
                    pause=false;
                    await Lire(operation);
                } finally {modification=false;Actualiser();}
            }
            private async Task Lire(string operation="lire") {
                if(ferme||lecture||!Associe||(modification&&operation=="lire"))return;
                lecture=true;
                string attendu=app.etat.Lire("cle_logs");
                try {
                    var r=await app.service.Appel("journal",new {operation,cle,apres=dernier},15);
                    if(ferme||attendu!=app.etat.Lire("cle_logs")||(pause&&operation=="lire"))return;
                    if(!r.Oui("ok")||r.Lire("cle")!=attendu){
                        if(r.Oui("ok"))EffacerMemoire();
                        erreur=r.Oui("ok")?"Actualisez le foyer":"Vérifiez le journal local et la disponibilité du disque.";
                        if(lignes.Count==0){vide.Visibility=Visibility.Visible;vide.Text=erreur;}
                        Actualiser();
                        if(operation!="lire")app.Afficher("Le journal n’a pas confirmé le changement. Actualisez le foyer.",true);
                        return;
                    }
                    if(cle!=attendu)EffacerMemoire();
                    bool changement=cle==""||operation!="lire"||erreur!="";
                    erreur="";
                    cle=attendu;fin=DateTime.UtcNow.AddSeconds(r.Nombre("secondes"));
                    long premier=(long)r.Nombre("premier");
                    dernier=(long)r.Nombre("dernier");
                    changement|=lignes.RemoveAll(t=>t.Id<premier||t.Id>dernier)>0;
                    if(dernier==0){session=tour="";ignores=0;}
                    ignores+=(int)r.Nombre("ignores");
                    foreach(var item in r.Liste("evenements").OfType<IDictionary<string,object>>()){
                        lignes.Add(new Trace(new Etat(item)));changement=true;
                    }
                    if(changement){
                        sessions.Clear();
                        foreach(var t in lignes)if(t.Session!=""&&t.Tour!="")sessions[t.Tour]=t.Session;
                        Filtrer();
                    }
                    Actualiser();
                } catch {
                    if(!ferme){erreur="Relancez la lecture du journal.";Actualiser();}
                } finally {lecture=false;}
            }
            private string Conversation(Trace ligne)=>sessions.TryGetValue(ligne.Tour,out var code)?code:ligne.Session;
            private void Selectionner() {
                var t=liste.SelectedItem as Trace;
                isoler.IsEnabled=Isole||t!=null;
                Libelle(isoler,Isole?"Tout afficher":t!=null&&Conversation(t)!=""?"Isoler la session":"Isoler l’échange");
                selection.Text=t==null?(Isole?"Vue limitée à la sélection":"Sélectionnez une ligne pour suivre son échange."):
                    (Conversation(t)!=""?"Session "+Conversation(t)+"  ·  ":"")+"Échange "+t.Tour+"  ·  "+t.Niveau;
                selection.ToolTip=selection.Text;
            }
            private void Isoler(){
                if(Isole){session=tour="";}
                else if(liste.SelectedItem is Trace t){
                    session=Conversation(t);tour=session==""?t.Tour:"";
                }
                recherche.Clear();source.SelectedIndex=filtre.SelectedIndex=0;Filtrer();
            }
            private void Filtrer(){
                if(ferme)return;
                string terme=recherche.Text.Trim();
                bool Retenir(Trace t) {
                    if((session!=""&&Conversation(t)!=session)||(tour!=""&&tour!=t.Tour))return false;
                    if(source.SelectedIndex>0&&t.Source!=(string)source.SelectedItem)return false;
                    if(filtre.SelectedIndex==1&&!t.Incident)return false;
                    if(filtre.SelectedIndex==2&&t.Source!="Dialogue"&&t.Source!="Alexa")return false;
                    if(filtre.SelectedIndex==3&&t.Code==""&&t.Source!="Music Assistant"&&t.Source!="Qobuz"&&
                       t.Source!="Home Assistant"&&!t.Titre.StartsWith("ASK CLI"))return false;
                    return terme==""||(t.Technique(Conversation(t))+" "+t.Prive).IndexOf(terme,StringComparison.CurrentCultureIgnoreCase)>=0;
                }
                Trace choisie=liste.SelectedItem as Trace;
                visibles=lignes.Where(Retenir).ToArray();
                liste.ItemsSource=visibles;
                if(choisie!=null&&visibles.Contains(choisie))liste.SelectedItem=choisie;
                if(visibles.Length>0&&!pause&&liste.SelectedItem==null)liste.ScrollIntoView(visibles.Last());
                vide.Text=lignes.Count==0?"Aucun événement. Ouvrez Studio Maison sur Alexa ou utilisez le lecteur.":"Aucun événement ne correspond à ces filtres.";
                vide.Visibility=visibles.Length==0?Visibility.Visible:Visibility.Collapsed;
                Actualiser();
            }
            internal string TexteExport() {
                var texte=new StringBuilder("Studio Maison · Journal technique · Heure locale\r\n");
                foreach(var t in visibles)texte.AppendLine(t.Technique(Conversation(t)));
                return texte.ToString();
            }
            private void Exporter(){
                if(modification||cle==""||cle!=app.etat.Lire("cle_logs"))return;
                var boite=new SaveFileDialog {Title="Exporter les lignes visibles sans les textes privés",
                    FileName="StudioMaison-logs-"+DateTime.Now.ToString("yyyyMMdd-HHmmss")+".txt",
                    Filter="Journal technique (*.txt)|*.txt",DefaultExt=".txt",AddExtension=true,OverwritePrompt=true};
                var copie=TexteExport();
                if(boite.ShowDialog(app)!=true||ferme||cle!=app.etat.Lire("cle_logs"))return;
                try {
                    File.WriteAllText(boite.FileName,copie,new UTF8Encoding(true));
                    app.Afficher("Journal technique exporté sans le texte des conversations.");
                } catch(Exception e) when(e is IOException||e is UnauthorizedAccessException||e is ArgumentException){
                    app.Afficher("Écriture impossible. Choisissez un autre dossier.",true);
                }
            }
        }
    }
}
