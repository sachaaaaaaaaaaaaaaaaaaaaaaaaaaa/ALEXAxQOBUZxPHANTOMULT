using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Management;
using System.Threading.Tasks;

namespace StudioMaison
{
    // L'EXE téléchargé attend la sortie de l'ancienne interface avant de déplacer
    // le dossier verrouillé. L'application installée supprime ensuite cette copie.
    internal static partial class Relance
    {
        const string Maj="--mise-a-jour", Retour="--apres-mise-a-jour";
        const string Nom="StudioMaison.exe";
        static readonly string Racine=Program.Racine;
        static readonly string Source=typeof(Program).Assembly.Location;
        static string identifiant,empreinte;

        static string Copie(string id) {
            if(!Guid.TryParseExact(id,"N",out _))throw new InvalidDataException();
            return Path.Combine(Distribution.Dossier,id,Nom);
        }

        static void Lancer(string cible,string action,string id,string sha,bool reprendre) {
            using(var courant=Process.GetCurrentProcess())
            using(var enfant=Process.Start(new ProcessStartInfo(cible,
                $"{action} {courant.Id} {courant.StartTime.ToFileTimeUtc()} {id} {sha} {(reprendre?1:0)}") {
                UseShellExecute=false,WorkingDirectory=Path.GetDirectoryName(cible)
            })) {
                if(enfant==null)throw new IOException();
            }
        }

        internal static bool Attendre(string[] args) {
            if(args.Length==0||(args[0]!=Maj&&args[0]!=Retour))return false;
            if(args.Length!=6||!int.TryParse(args[1],out int pid)||pid<=0||
                !long.TryParse(args[2],out long debut)||(args[5]!="1"&&args[5]!="0"))throw new InvalidDataException();
            string copie=Copie(args[3]);
            Distribution.VerifierDossier(Path.GetDirectoryName(copie));
            if(!String.Equals(Source,args[0]==Maj?copie:Path.Combine(Racine,Nom),StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException();
            Distribution.VerifierExecutable(Source,args[4],typeof(Program).Assembly.GetName().Version);
            Process avant=null;
            try {avant=Process.GetProcessById(pid);} catch(ArgumentException) { }
            if(avant!=null)using(avant) {
                try {
                    if(avant.StartTime.ToFileTimeUtc()==debut&&!avant.WaitForExit(30000))
                        throw new IOException("Fermez l’ancienne fenêtre de Studio Maison et réessayez.");
                } catch(InvalidOperationException) { } // Le processus s'est déjà terminé.
            }
            if(args[0]==Retour) {
                Distribution.Nettoyer(copie);
                return false;
            }
            identifiant=args[3];empreinte=args[4];
            return args[5]=="1";
        }

        internal static bool OuvrirInstallation(string racine) {
            if(identifiant==null)return false;
            string chemin=Path.Combine(racine,Nom);
            try {
                using(File.OpenRead(chemin)) {
                    Distribution.VerifierExecutable(chemin,empreinte,typeof(Program).Assembly.GetName().Version);
                    Lancer(chemin,Retour,identifiant,empreinte,false);
                    return true;
                }
            } catch(Exception) {return false;} // Conserver l'interface actuelle si le raccourci est indisponible.
        }

        internal static bool Demarrer() {
            try {return new Services(Racine).Appel("demarrer",null,40).GetAwaiter().GetResult().Oui("ok");}
            catch(Exception) {return false;}
        }

        static bool Correspond(string exe,string commande,string racine) {
            if(exe==null||commande==null)return false;
            string runtime=Path.Combine(racine,@"runtime\python");
            if(!new[]{"python.exe","pythonw.exe"}.Any(n=>String.Equals(exe,Path.Combine(runtime,n),StringComparison.OrdinalIgnoreCase)))return false;
            string script=Path.Combine(racine,@"pilote\alexa_pc.py");
            return new[]{script,Services.Q(script)}.Any(s=>commande.EndsWith(" "+s+" --automatique",StringComparison.OrdinalIgnoreCase));
        }

        static bool RelaisDeCetteInstallation(string racine) {
            using(var requete=new ManagementObjectSearcher(
                "SELECT ExecutablePath,CommandLine FROM Win32_Process WHERE Name='python.exe' OR Name='pythonw.exe'"))
            using(var liste=requete.Get()) {
                foreach(ManagementObject p in liste)
                    using(p)if(Correspond(p["ExecutablePath"] as string,p["CommandLine"] as string,racine))return true;
                return false;
            }
        }

        internal static async Task<bool> ArreterSiActif(Services service,Func<string,bool> local) {
            var etat=await service.Appel("etat");
            if(!etat.Oui("ok")||!etat.ContainsKey("relais")||etat.Oui("restauration"))
                throw new InvalidOperationException("Vérifiez la connexion et la restauration du relais dans Réglages avant l’installation.");
            if(!etat.Oui("relais"))return false;
            if(!await Task.Run(()=>local(service.Racine)))
                throw new InvalidOperationException("Un relais fonctionne depuis une autre copie ou n’a pas pu être identifié. Arrêtez-le depuis sa propre installation.");
            var pc=etat.Liste("pieces").OfType<IDictionary<string,object>>().Select(p=>new Etat(p)).FirstOrDefault(p=>p.Lire("cle")=="pc");
            if(pc!=null) {
                if(etat.Lire("piece")!=pc.Lire("zone"))etat=await service.Appel("etat",new {piece=pc.Lire("zone")});
                if(!etat.Oui("ok")||!etat.Oui("lecteur")||etat.Lire("piece")!=pc.Lire("zone")||etat.Lire("lecture")=="playing")
                    throw new InvalidOperationException("Mettez le lecteur du PC en pause ou arrêtez le relais dans Réglages avant d’installer.");
            }
            var arret=await service.Appel("arreter",null,80);
            if(!arret.Oui("ok"))throw new InvalidOperationException("Arrêt non confirmé. Vérifiez le relais dans Réglages.");
            var duree=Stopwatch.StartNew();
            do {
                etat=await service.Appel("etat");
                if(etat.Oui("ok")&&etat.ContainsKey("relais")&&!etat.Oui("relais")&&!etat.Oui("restauration"))return true;
                await Task.Delay(1500);
            } while(duree.Elapsed<TimeSpan.FromMinutes(2));
            throw new InvalidOperationException("La restauration de la destination Alexa prend trop de temps. Vérifiez le relais dans Réglages avant de réessayer.");
        }

        internal static async Task Installer(Services service,string chemin,string sha,Version version) {
            string id=Path.GetFileName(Path.GetDirectoryName(chemin));
            if(chemin!=Copie(id)||version<=typeof(Program).Assembly.GetName().Version)throw new InvalidDataException();
            Distribution.VerifierDossier(Path.GetDirectoryName(chemin));
            using(File.OpenRead(chemin)) {
                await Task.Run(()=>Distribution.VerifierExecutable(chemin,sha,version));
                bool reprendre=await ArreterSiActif(service,RelaisDeCetteInstallation);
                try {Lancer(chemin,Maj,id,sha,reprendre);}
                catch {
                    if(reprendre)await service.Appel("demarrer",null,40);
                    throw;
                }
            }
        }
    }
}
