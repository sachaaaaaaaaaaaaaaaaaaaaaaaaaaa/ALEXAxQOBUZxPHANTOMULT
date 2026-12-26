using System;
using System.CodeDom.Compiler;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Microsoft.CSharp;

namespace StudioMaison
{
    internal static class TestsDistribution
    {
        private const string Depot="sachaaaaaaaaaaaaaaaaaaaaaaaaaaa/ALEXAxQOBUZxPHANTOMULT";
        private const string Api="https://api.github.com/repos/"+Depot+"/releases/latest";
        private const string Base="https://github.com/"+Depot+"/releases/";
        private const string Url=Base+"download/v42.7.3/StudioMaison.exe";
        private const string Cdn="https://release-assets.githubusercontent.com/github-production-release-asset/1506138472/00000000-0000-0000-0000-000000000001?test=1";
        private static string Sha(byte[] octets) {
            using(var h=SHA256.Create())return BitConverter.ToString(h.ComputeHash(octets)).Replace("-","").ToLowerInvariant();
        }

        private sealed class GitHub : HttpMessageHandler
        {
            internal string Json,Destination=Cdn;
            internal byte[] Exe,Somme;
            internal int Requetes;
            internal bool HorsLigne;
            internal GitHub(byte[] exe,string nom="StudioMaison.exe") {
                Exe=exe;
                Somme=Encoding.ASCII.GetBytes(Sha(exe)+"  "+nom+"\r\n");
                object Fichier(string extension,byte[] octets) => new {
                    name="StudioMaison.exe"+extension,state="uploaded",size=octets.Length,
                    digest="sha256:"+Sha(octets),browser_download_url=Url+extension
                };
                Json=new JavaScriptSerializer().Serialize(new {
                    tag_name="v42.7.3",draft=false,prerelease=false,html_url=Base+"tag/v42.7.3",
                    assets=new[]{Fichier("",exe),Fichier(".sha256",Somme)}
                });
            }
            protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage demande,CancellationToken jeton) {
                Requetes++;
                if(HorsLigne)throw new HttpRequestException();
                if(demande.Method!=HttpMethod.Get||demande.Headers.Authorization!=null||demande.Headers.Contains("Cookie"))
                    throw new Exception("Requête inattendue vers le dépôt de mise à jour.");
                var reponse=new HttpResponseMessage(HttpStatusCode.OK);
                switch(demande.RequestUri.OriginalString) {
                    case Api:reponse.Content=new StringContent(Json);break;
                    case Url+".sha256":reponse.Content=new ByteArrayContent(Somme);break;
                    case Url:
                        reponse.StatusCode=HttpStatusCode.Found;
                        reponse.Headers.Location=new Uri(Destination,UriKind.RelativeOrAbsolute);
                        break;
                    case Cdn:reponse.Content=new ByteArrayContent(Exe);break;
                    default:throw new Exception("Hôte ou chemin non autorisé.");
                }
                return Task.FromResult(reponse);
            }
        }

        private static byte[] Exemple(string dossier,string architecture="x64") {
            // Génère des métadonnées Windows réalistes. Ce fichier de test n'est jamais exécuté.
            string chemin=Path.Combine(dossier,"StudioMaison.exe");
            using(var compilateur=new CSharpCodeProvider()) {
                var options=new CompilerParameters {GenerateExecutable=true,OutputAssembly=chemin,CompilerOptions="/platform:"+architecture};
                var resultat=compilateur.CompileAssemblyFromSource(options,
                    @"using System.Reflection;
                      [assembly: AssemblyVersion(""42.7.3.0"")]
                      [assembly: AssemblyFileVersion(""42.7.3.0"")]
                      [assembly: AssemblyProduct(""Studio Maison"")]
                      [assembly: AssemblyCompany(""Studio Maison"")]
                      class Exemple { static void Main() {} }");
                if(resultat.Errors.HasErrors)throw new Exception("Échec de préparation de l’exécutable fictif.");
            }
            return File.ReadAllBytes(chemin);
        }

        private static void Refuser(Action action) {
            try {action();}
            catch(InvalidDataException){return;}
            throw new Exception("Une mise à jour invalide a été acceptée.");
        }

        internal static void Verifier() {
            string dossier=Path.Combine(Path.GetTempPath(),"StudioMaison-Test-"+Guid.NewGuid().ToString("N"));
            string cache=Path.Combine(dossier,"cache");
            Directory.CreateDirectory(cache);
            try {
                var exe=Exemple(dossier);
                Distribution Offre(GitHub serveur)=>Distribution.DerniereAsync(CancellationToken.None,serveur).GetAwaiter().GetResult();
                string Charger(GitHub serveur)=>Offre(serveur).TelechargerAsync(null,CancellationToken.None,serveur,cache).GetAwaiter().GetResult();
                var faux=new GitHub(exe);
                string fichier=Charger(faux);
                if(faux.Requetes!=4||!File.ReadAllBytes(fichier).SequenceEqual(exe))throw new Exception("Téléchargement de test incomplet.");
                Refuser(()=>Distribution.VerifierExecutable(fichier,Sha(exe),new Version(42,7,4,0)));
                File.AppendAllText(fichier,"!");
                Refuser(()=>Distribution.VerifierExecutable(fichier,Sha(exe),new Version(42,7,3,0)));
                Distribution.Nettoyer(fichier,cache);

                foreach(string invalide in new[]{
                    faux.Json.Replace("v42.7.3","v42.7.3-beta"),faux.Json.Replace("v42.7.3","v042.7.3"),
                    faux.Json.Replace("false","true"),faux.Json.Replace("sha256:","md5:"),
                    faux.Json.Replace("uploaded","new"),faux.Json.Replace("https://","http://"),
                    faux.Json.Replace(Url,Url+"?autre"),faux.Json.Replace(".sha256",".exe"),
                    faux.Json.Replace("\"size\":84","\"size\":200"),"{}","{"}) {
                    Refuser(()=>Offre(new GitHub(exe){Json=invalide}));
                }
                foreach(string destination in new[]{Cdn.Replace("https:","http:"),Cdn.Replace(".com/",".com.example.org/"),
                    Cdn.Replace("1506138472","123"),Cdn.Replace("https://","https://compte@"),"/autre",Cdn+"#fragment"})
                    Refuser(()=>Charger(new GitHub(exe){Destination=destination}));
                Refuser(()=>Charger(new GitHub(exe){Json=faux.Json.Replace(Sha(faux.Somme),new string('0',64))}));
                Refuser(()=>Charger(new GitHub(exe){Json=faux.Json.Replace(Sha(exe),new string('0',64))}));
                Refuser(()=>Charger(new GitHub(exe,"AutreFichier.exe")));
                Refuser(()=>Charger(new GitHub(exe){Somme=new byte[84]}));
                Refuser(()=>Charger(new GitHub(exe){Exe=new byte[exe.Length]}));
                Refuser(()=>Charger(new GitHub(exe){Exe=new byte[exe.Length-1]}));
                Refuser(()=>Charger(new GitHub(new byte[512])));
                var x86=Exemple(dossier,"x86");
                Refuser(()=>Charger(new GitHub(x86)));
                try {Offre(new GitHub(exe){HorsLigne=true});throw new Exception("Échec réseau ignoré.");}
                catch(HttpRequestException){}
                try {
                    Offre(faux).TelechargerAsync(null,new CancellationToken(true),faux,cache).GetAwaiter().GetResult();
                    throw new Exception("Annulation ignorée.");
                } catch(OperationCanceledException){}
                if(Directory.EnumerateFileSystemEntries(cache).Any())throw new Exception("Téléchargement incomplet laissé dans le cache.");
            } finally {Directory.Delete(dossier,true);}
        }
    }
}
