using System;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;

[assembly: AssemblyCompany("Studio Maison")]
[assembly: AssemblyProduct("Studio Maison")]
[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]
#if ANCIENNE
[assembly: AssemblyVersion("3.1.0.0")]
[assembly: AssemblyFileVersion("3.1.0.0")]
#else
[assembly: AssemblyVersion("3.2.0.0")]
[assembly: AssemblyFileVersion("3.2.0.0")]
#endif

namespace StudioMaison
{
    // Deux petits EXE de test utilisent la même logique que l'application. Toutes les
    // destinations dérivent du GUID de cet essai, jamais du profil Windows du foyer.
    internal static class Program
    {
        static readonly string Id=Guid.ParseExact(Environment.GetCommandLineArgs()[1].StartsWith("--")
            ? Environment.GetCommandLineArgs()[4] : Environment.GetCommandLineArgs()[1],"N").ToString("N");
        static readonly string Temp=Path.GetFullPath(Path.GetTempPath());
        internal static readonly string Local=Path.Combine(Temp,"StudioMaison-test-source-"+Id,"Profil temporaire");
        internal static readonly string Racine=Path.Combine(Temp,"StudioMaison-test-app-"+Id);

        sealed class Inactif : Services {
            public Inactif():base(Program.Racine){}
            internal override Task<Etat> Appel(string action,object data=null,int attente=20,bool alexa=false){
                if(action!="etat")throw new InvalidOperationException(action);
                return Task.FromResult(new Etat{{"ok",true},{"relais",false}});
            }
        }

        static void AttendreEnfant(string marque) {
            // Garder le mutex et le marqueur d’installation pendant le démarrage du fils.
            if(!SpinWait.SpinUntil(()=>File.Exists(Path.Combine(Local,marque)),15000))
                throw new TimeoutException(marque);
            Thread.Sleep(150);
        }

        static int Main(string[] args) {
            AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling",false);
            AppContext.SetSwitch("Switch.System.IO.BlockLongPaths",false);
            Distribution.VerifierDossier(Local);
            try {
                if(args.Length==1) {
                    Deploiement.InstallerPourTest(Racine,null);
                    return 0;
                }
                bool installation=args[0]=="--mise-a-jour", retour=args[0]=="--apres-mise-a-jour";
                if(installation||retour)File.WriteAllText(Path.Combine(Local,installation?"enfant":"retour"),"");
                if(Relance.Attendre(args))throw new Exception("Le relais était arrêté.");
                using(var mutex=new Mutex(true,@"Local\StudioMaison.Test-"+Id,out bool premier)) {
                    if(!premier)throw new IOException("La fenêtre précédente possède encore le mutex.");
                    string racine=Deploiement.InstallerPourTest(Racine,null);
                    if(installation) {
                        if(!Relance.OuvrirInstallation(racine))throw new Exception("Relance impossible.");
                        AttendreEnfant("retour");
                    } else if(retour) {
                        if(Directory.Exists(Path.Combine(Distribution.Dossier,Id))||
                           File.ReadAllText(Path.Combine(racine,@"pilote\bureau.py"))!="nouvelle")
                            throw new Exception("Copie temporaire présente ou mauvais contenu.");
                        File.WriteAllText(Path.Combine(Local,"termine"),typeof(Program).Assembly.GetName().Version.ToString());
                    } else {
                        string chemin=Path.Combine(Distribution.Dossier,Id,"StudioMaison.exe");
                        Relance.Installer(new Inactif(),chemin,args[1],new Version(3,2,0,0)).GetAwaiter().GetResult();
                        AttendreEnfant("enfant");
                    }
                }
                return 0;
            } catch(Exception e) {
                File.AppendAllText(Path.Combine(Local,"erreur"),e.ToString());
                return 1;
            }
        }
    }
}
