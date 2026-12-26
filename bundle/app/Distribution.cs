using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Objet = System.Collections.Generic.Dictionary<string, object>;

namespace StudioMaison
{
    // Aucun paramètre du foyer ne participe à la construction des requêtes.
    internal sealed class Distribution
    {
        private const string Depot="sachaaaaaaaaaaaaaaaaaaaaaaaaaaa/ALEXAxQOBUZxPHANTOMULT";
        private const string Api="https://api.github.com/repos/"+Depot+"/releases/latest";
        private const string Releases="https://github.com/"+Depot+"/releases/";
        private const string Exe="StudioMaison.exe", Somme=Exe+".sha256";
        private const int MaxExe=384*1024*1024, MaxJson=512*1024;
        private const string Stockage="https://release-assets.githubusercontent.com/github-production-release-asset/1506138472/";
        private readonly string sommeDigest;
        private readonly int sommeTaille;
        internal Version Version { get; }
        internal string Etiquette { get; }
        internal string Empreinte { get; }
        internal long Taille { get; }
        internal string Page => Releases+"tag/"+Etiquette;
        private string Url(string nom) => Releases+"download/"+Etiquette+"/"+nom;

        private Distribution(Objet publication) {
            Etiquette=publication["tag_name"] as string;
            if(!Equals(publication["draft"],false)||!Equals(publication["prerelease"],false)||
               !Regex.IsMatch(Etiquette??"",@"\Av(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}\z")||
               (publication["html_url"] as string)!=Page) throw new InvalidDataException();
            Version=new Version(Etiquette.Substring(1)+".0");
            if(Math.Max(Version.Major,Math.Max(Version.Minor,Version.Build))>65534)throw new InvalidDataException();
            var fichiers=(object[])publication["assets"];
            Empreinte=Fichier(fichiers,Exe,MaxExe,out int taille);
            Taille=taille;
            sommeDigest=Fichier(fichiers,Somme,128,out sommeTaille);
        }

        private string Fichier(object[] fichiers,string nom,int maximum,out int taille) {
            Objet retenu=null;
            foreach(Objet fichier in fichiers) {
                if(!String.Equals(fichier["name"] as string,nom,StringComparison.OrdinalIgnoreCase))continue;
                if(retenu!=null||(fichier["name"] as string)!=nom)throw new InvalidDataException();
                retenu=fichier;
            }
            if(retenu==null||(retenu["state"] as string)!="uploaded"||
               (retenu["browser_download_url"] as string)!=Url(nom))throw new InvalidDataException();
            taille=(int)retenu["size"];
            string digest=retenu["digest"] as string;
            if(taille<1||taille>maximum||!Regex.IsMatch(digest??"",@"\Asha256:[0-9a-f]{64}\z"))
                throw new InvalidDataException();
            return digest.Substring(7);
        }

        private static HttpClient Client(HttpMessageHandler transport) {
            var client=new HttpClient(transport??new HttpClientHandler {
                AllowAutoRedirect=false,UseCookies=false,UseDefaultCredentials=false
            },transport==null) { Timeout=Timeout.InfiniteTimeSpan };
            client.DefaultRequestHeaders.UserAgent.ParseAdd("StudioMaison-Windows");
            return client;
        }

        // Une seule redirection est admise, pour les assets de ce dépôt uniquement.
        private static async Task LireAsync(HttpClient client,string url,Stream sortie,int limite,
                CancellationToken jeton,IProgress<int> progression=null) {
            jeton.ThrowIfCancellationRequested();
            var reponse=await client.GetAsync(url,HttpCompletionOption.ResponseHeadersRead,jeton).ConfigureAwait(false);
            if(url!=Api&&reponse.StatusCode==HttpStatusCode.Found) {
                Uri cible;
                using(reponse) {
                    cible=reponse.Headers.Location;
                    if(cible==null||!cible.IsAbsoluteUri||!cible.IsWellFormedOriginalString()||
                        !cible.OriginalString.StartsWith(Stockage,StringComparison.Ordinal)||cible.Fragment.Length!=0||
                        !Guid.TryParseExact(cible.OriginalString.Substring(Stockage.Length).Split('?')[0],"D",out _))
                        throw new InvalidDataException();
                }
                reponse=await client.GetAsync(cible,HttpCompletionOption.ResponseHeadersRead,jeton).ConfigureAwait(false);
            }
            using(reponse)
            using(jeton.Register(reponse.Dispose)) {
                jeton.ThrowIfCancellationRequested();
                if((int)reponse.StatusCode>=300&&(int)reponse.StatusCode<400)throw new InvalidDataException();
                if(reponse.StatusCode!=HttpStatusCode.OK)throw new HttpRequestException();
                var longueur=reponse.Content.Headers.ContentLength;
                if(longueur>limite||(url!=Api&&longueur.HasValue&&longueur!=limite))throw new InvalidDataException();
                using(var entree=await reponse.Content.ReadAsStreamAsync().ConfigureAwait(false)) {
                    var tampon=new byte[81920];
                    int total=0,pourcentage=-1,n;
                    while((n=await entree.ReadAsync(tampon,0,tampon.Length,jeton).ConfigureAwait(false))>0) {
                        total+=n;
                        if(total>limite)throw new InvalidDataException();
                        await sortie.WriteAsync(tampon,0,n,jeton).ConfigureAwait(false);
                        int p=(int)(total*100L/limite);
                        if(p!=pourcentage){pourcentage=p;progression?.Report(p);}
                    }
                    if(url!=Api&&total!=limite)throw new InvalidDataException();
                }
            }
        }

        internal static async Task<Distribution> DerniereAsync(CancellationToken jeton,HttpMessageHandler transport=null) {
            using(var client=Client(transport))
            using(var delai=CancellationTokenSource.CreateLinkedTokenSource(jeton))
            using(var flux=new MemoryStream()) {
                delai.CancelAfter(TimeSpan.FromSeconds(15));
                await LireAsync(client,Api,flux,MaxJson,delai.Token).ConfigureAwait(false);
                try {
                    var json=new JavaScriptSerializer {MaxJsonLength=MaxJson,RecursionLimit=24};
                    return new Distribution((Objet)json.DeserializeObject(new UTF8Encoding(false,true).GetString(flux.ToArray())));
                } catch(Exception ex) when(ex is ArgumentException||ex is KeyNotFoundException||ex is InvalidCastException||
                     ex is NullReferenceException||ex is InvalidOperationException||ex is FormatException||ex is OverflowException) {
                    throw new InvalidDataException();
                }
            }
        }

        private static string Calculer(Stream flux) {
            using(var sha=SHA256.Create())return BitConverter.ToString(sha.ComputeHash(flux)).Replace("-","").ToLowerInvariant();
        }

        // Lecture des métadonnées uniquement. L'exécutable n'est ni chargé ni lancé.
        internal static void VerifierExecutable(string chemin,string sha256,Version version) {
            if((File.GetAttributes(chemin)&FileAttributes.ReparsePoint)!=0)throw new InvalidDataException();
            using(var flux=new FileStream(chemin,FileMode.Open,FileAccess.Read,FileShare.Read)) {
                if(flux.Length>MaxExe||Calculer(flux)!=sha256)throw new InvalidDataException();
                AssemblyName identite;
                try {identite=AssemblyName.GetAssemblyName(chemin);}
                catch(Exception ex) when(ex is BadImageFormatException||ex is FileLoadException) {throw new InvalidDataException();}
                var info=FileVersionInfo.GetVersionInfo(chemin);
                if(identite.Name!="StudioMaison"||identite.ProcessorArchitecture!=ProcessorArchitecture.Amd64||
                    identite.Version!=version||info.OriginalFilename!=Exe||info.CompanyName!="Studio Maison"||
                    info.ProductName!="Studio Maison"||info.FileVersion!=version.ToString()||info.ProductVersion!=version.ToString())
                    throw new InvalidDataException();
            }
        }

        internal static string Dossier {
            get {
                string local=Program.Local;
                if(String.IsNullOrWhiteSpace(local))throw new IOException();
                return Path.Combine(local,"StudioMaison","MisesAJour");
            }
        }

        internal static void VerifierDossier(string chemin) {
            for(var d=new DirectoryInfo(chemin);d!=null;d=d.Parent) {
                FileAttributes attributs;
                try {attributs=File.GetAttributes(d.FullName);}
                catch(DirectoryNotFoundException){continue;}
                catch(FileNotFoundException){continue;}
                if((attributs&(FileAttributes.Directory|FileAttributes.ReparsePoint))!=FileAttributes.Directory)
                    throw new IOException();
            }
        }

        internal static void Nettoyer(string chemin,string racine=null) {
            if(String.IsNullOrEmpty(chemin))return;
            try {
                string dossier=Path.GetDirectoryName(chemin);
                if(!Guid.TryParseExact(Path.GetFileName(dossier),"N",out _)||
                   Path.GetDirectoryName(dossier)!=(racine??Dossier)||Path.GetFileName(chemin)!=Exe)return;
                VerifierDossier(dossier);
                File.Delete(chemin+".part");
                File.Delete(chemin);
                Directory.Delete(dossier,false);
            } catch(IOException){} catch(UnauthorizedAccessException){}
        }

        internal async Task<string> TelechargerAsync(IProgress<int> progression,CancellationToken jeton,
                HttpMessageHandler transport=null,string racine=null) {
            using(var client=Client(transport))
            using(var delai=CancellationTokenSource.CreateLinkedTokenSource(jeton)) {
                delai.CancelAfter(TimeSpan.FromMinutes(15));
                using(var flux=new MemoryStream()) {
                    await LireAsync(client,Url(Somme),flux,sommeTaille,delai.Token).ConfigureAwait(false);
                    flux.Position=0;
                    if(Calculer(flux)!=sommeDigest||!Regex.IsMatch(Encoding.ASCII.GetString(flux.ToArray()),
                        @"\A"+Empreinte+@"  StudioMaison\.exe(?:\r?\n)?\z"))throw new InvalidDataException();
                }
                string dossier=Path.Combine(racine??Dossier,Guid.NewGuid().ToString("N"));
                string final=Path.Combine(dossier,Exe);
                VerifierDossier(dossier);
                Directory.CreateDirectory(dossier);
                try {
                    VerifierDossier(dossier);
                    using(var fichier=new FileStream(final+".part",FileMode.CreateNew,FileAccess.Write,FileShare.None,81920,true))
                        await LireAsync(client,Url(Exe),fichier,(int)Taille,delai.Token,progression).ConfigureAwait(false);
                    delai.Token.ThrowIfCancellationRequested();
                    VerifierExecutable(final+".part",Empreinte,Version);
                    delai.Token.ThrowIfCancellationRequested();
                    File.Move(final+".part",final);
                    return final;
                } catch {Nettoyer(final,racine);throw;}
            }
        }
    }
}
