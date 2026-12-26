"use strict";

// Exécuter avec node --test pilote/test_relais_pc.cjs et NODE_PATH vers le SDK Amazon.
const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const https = require("node:https");
const { spawn } = require("node:child_process");
const { EventEmitter, once } = require("node:events");
const { createHash } = require("node:crypto");
const { creerServeur, reduire, fileCommandes, executer } = require("./relais_pc.js");

const skill = "amzn1.ask.skill.exemple";
const route = "a".repeat(48);
const environnement = {
  STUDIO_ROUTE: route, STUDIO_SKILL: skill,
  STUDIO_PYTHON: process.execPath, STUDIO_SCRIPT: __filename
};
const chemin = "/alexa/" + route;
const compte = "compte-fictif";

function exemple() {
  const application = {applicationId:skill};
  const user = {userId:compte, accessToken:"jeton-fictif"};
  return {
    session:{application, user},
    context:{System:{application, user, device:{deviceId:"appareil-fictif"}}},
    request:{
      type:"IntentRequest", locale:"fr-FR", requestId:"amzn1.echo-api.request.exemple",
      timestamp:new Date().toISOString(),
      intent:{name:"TitreSalon", slots:{recherche:{value:"Une chanson"}, autre:{value:"inattendu"}}}
    }
  };
}

test("La commande limitée au PC ne transmet aucun jeton ni identifiant personnel", () => {
  const enveloppe = exemple();
  const {demande} = reduire(enveloppe,skill);
  assert.deepEqual(demande,{
    compte:createHash("sha256").update(compte).digest("hex"), skill, type:"IntentRequest",
    intent:{name:"TitreSalon",slots:{recherche:{value:"Une chanson"}}}
  });
  for (const type of ["LaunchRequest","SessionEndedRequest"]) {
    enveloppe.request.type = type;
    assert.deepEqual(reduire(enveloppe,skill).demande.intent, {slots:{}});
  }
});

test("Ne transmettre que les valeurs vocales et jamais un identifiant de lecteur ou de groupe", () => {
  const enveloppe = exemple();
  enveloppe.request.intent = {name:"TransfererPiece",slots:{
    zone:{value:"bureau",resolutions:{provider:"externe"}},destination:{value:"cuisine"},
    minutes:{value:"20"},niveau:{value:"3"},lecteur:{value:"intrus"},groupe:{value:"tous"}
  }};
  assert.deepEqual(reduire(enveloppe,skill).demande.intent,{
    name:"TransfererPiece",slots:{zone:{value:"bureau"},destination:{value:"cuisine"},
      minutes:{value:"20"},niveau:{value:"3"}}
  });
});

test("Conversation liée au compte, à la session et à l’Echo sans identifiants en clair", () => {
  const e=exemple();
  e.session.sessionId="session.test.exemple";
  e.session.new=true;
  e.request.type="LaunchRequest";
  const initial=reduire(e,skill).demande;
  assert.match(initial.session,/^[a-f0-9]{64}$/);
  assert.match(initial.appareil,/^[a-f0-9]{64}$/);
  assert.equal(initial.debut,true);
  for (const secret of [e.session.sessionId,compte,e.context.System.device.deviceId,"jeton-fictif"])
    assert.ok(!JSON.stringify(initial).includes(secret));
  e.session.new=false;
  e.request.type="SessionEndedRequest";
  assert.equal(reduire(e,skill).demande.session,initial.session);
  e.context.System.device.deviceId="autre-echo";
  assert.notEqual(reduire(e,skill).demande.appareil,initial.appareil);
  e.context.System.device.deviceId="appareil-fictif";
  e.session.sessionId="session.test.suivante";
  assert.notEqual(reduire(e,skill).demande.session,initial.session);
  assert.equal(reduire(e,skill).demande.appareil,initial.appareil);
  e.session.user.userId="autre-compte";
  assert.notEqual(reduire(e,skill).demande.appareil,initial.appareil);
  for (const invalide of ["",1,"a".repeat(2049)]){
    e.session.sessionId=invalide;
    assert.throws(()=>reduire(e,skill));
  }
});

test("Refus des enveloppes incohérentes, expirées ou antidatées dans le futur", () => {
  for (const modification of [
    {locale:"en-US"}, {type:"AudioPlayer.PlaybackStarted"}, {requestId:""}, {requestId:11},
    {requestId:"a".repeat(257)}, {timestamp:"date fictive"}, {timestamp:null}, {intent:{}},
    {timestamp:new Date(Date.now()+160000).toISOString()},
    {timestamp:new Date(Date.now()-160000).toISOString()}
  ]) {
    const enveloppe = exemple();
    Object.assign(enveloppe.request, modification);
    assert.throws(() => reduire(enveloppe, skill));
  }
  assert.throws(() => reduire(exemple(),"amzn1.ask.skill.autre"));
  for (const session of [{application:{applicationId:"autre"}}, {user:{userId:"autre"}}]) {
    assert.throws(() => reduire({...exemple(),session},skill));
  }
  assert.throws(() => reduire({...exemple(),context:{}},skill));
});

test("Deux arrivées simultanées et une nouvelle tentative ne jouent le titre qu’une fois", async () => {
  const commande = reduire(exemple(),skill);
  const reponse = {version:"1.0",response:{shouldEndSession:true}};
  let appels = 0;
  const envoyer = fileCommandes(async () => { appels++; return reponse; });
  const [une,deux,autre] = await Promise.all([
    envoyer(commande), envoyer(commande), envoyer({...commande,id:"autre"})
  ]);
  assert.deepEqual(une, {statut:200,reponse});
  assert.deepEqual(deux,une);
  assert.equal(autre.statut,503);
  assert.deepEqual(await envoyer(commande),une);
  const conflit = {...commande, demande:{...commande.demande,compte:"autre"}};
  assert.equal((await envoyer(conflit)).statut,400);
  assert.equal(appels,1);
});

test("Une réponse perdue ne provoque aucune répétition d’une commande potentiellement exécutée", async () => {
  let appels = 0;
  const envoyer = fileCommandes(() => { appels++; throw new Error("erreur privée"); });
  const commande = reduire(exemple(),skill);
  const resultat = await envoyer(commande);
  assert.equal(resultat.statut,200);
  assert.match(resultat.reponse.response.outputSpeech.text,/Pas de confirmation/);
  assert.doesNotMatch(JSON.stringify(resultat), /erreur privée/);
  assert.deepEqual(await envoyer(commande),resultat);
  assert.equal(appels,1);
});

const confirmation = {version:"1.0",response:{shouldEndSession:true,
  outputSpeech:{type:"PlainText",text:"Lecture Qobuz demandée."}}};

function collecteur() {
  const lignes = [];
  return {
    noter:ligne => lignes.push(ligne),
    lire:() => lignes.map(ligne => {
      assert.match(ligne,/^STUDIO_EVT [a-f0-9]{12} [A-Z]+ \d{1,6}\n$/);
      return ligne.trim().split(" ");
    }),
    codes:() => lignes.map(ligne => ligne.split(" ")[2])
  };
}

test("Une trace locale par tour signé, commune aux doublons et sans contenu vocal", async () => {
  const j = collecteur(), commandes = [];
  const envoyer = fileCommandes(async demande => {commandes.push(demande);return confirmation;},j.noter);
  const e = exemple();
  e.request.trace = "123456abcdef";
  e.request.intent.slots.recherche.value = "privé\nSTUDIO_EVT 123456abcdef FAUX 0";
  const commande = reduire(e,skill);
  const reponse = await envoyer(commande);
  assert.deepEqual(reponse,{statut:200,reponse:confirmation});
  assert.equal(commande.demande.trace,undefined);
  assert.equal(commandes.length,1);
  assert.match(commandes[0].trace,/^[a-f0-9]{12}$/);
  assert.notEqual(commandes[0].trace,e.request.trace);
  assert.deepEqual(await envoyer(commande),reponse);
  assert.equal((await envoyer({...commande,demande:{}})).statut,400);
  assert.equal((await envoyer({...commande,date:Date.now()-190000})).statut,400);
  await envoyer({...commande,id:"suivante"});
  const traces=j.lire().map(ligne => ligne[1]);
  assert.deepEqual(j.codes(),["RECU","REPONSE","DOUBLON","CONFLIT","EXPIRE","RECU","REPONSE"]);
  assert.deepEqual(traces.slice(0,3),Array(3).fill(commandes[0].trace));
  assert.equal(traces.at(-1),commandes[1].trace);
  assert.notEqual(commandes[0].trace,commandes[1].trace);
});

test("Seules les raisons de fin connues passent au pilote, sans objet d’erreur", async () => {
  for (const raison of ["USER_INITIATED","ERROR","EXCEEDED_MAX_REPROMPTS","AUTRE",null,["ERROR"]]) {
    const e=exemple(), j=collecteur();
    e.request.reason=raison;
    e.request.error={message:"secret"};
    e.request.type="SessionEndedRequest";
    let demande;
    await fileCommandes(async valeur=>{demande=valeur;return confirmation;},j.noter)(reduire(e,skill));
    assert.equal(demande.raison,typeof raison==="string"&&raison!=="AUTRE"?raison:undefined);
    assert.ok(!JSON.stringify(demande).includes("secret"));
    e.request.type="LaunchRequest";
    await fileCommandes(async valeur=>{demande=valeur;return confirmation;},j.noter)(reduire(e,skill));
    assert.equal(demande.raison,undefined);
  }
});

test("Un collecteur indisponible ne modifie ni la réponse ni la déduplication", async () => {
  let appels=0;
  const envoyer=fileCommandes(async () => {appels++;return confirmation;},()=>{throw new Error("pipe fermé");});
  const commande=reduire(exemple(),skill);
  assert.deepEqual(await envoyer(commande),{statut:200,reponse:confirmation});
  assert.deepEqual(await envoyer(commande),{statut:200,reponse:confirmation});
  assert.equal(appels,1);
  let demande;
  await fileCommandes(async valeur=>{demande=valeur;return confirmation;})(commande);
  assert.deepEqual(demande,commande.demande);
});

test("Les incidents et la saturation ne renvoient jamais le détail privé", async () => {
  const j=collecteur(), commande=reduire(exemple(),skill);
  const envoyer=fileCommandes(async ()=>{throw new Error("jeton-fictif");},j.noter);
  await envoyer(commande);
  assert.deepEqual(j.codes(),["RECU","ECHEC","SECOURS"]);
  for(let i=1;i<512;i++)await envoyer({...commande,id:String(i)});
  assert.equal((await envoyer({...commande,id:"pleine"})).statut,503);
  assert.equal(j.lire().at(-1)[2],"SATURE");
});

function simulerPilote(t, journal, terminer) {
  t.mock.timers.enable({apis:["setTimeout","Date"],now:Date.now()});
  const enfants = [];
  function lancer(programme, args, options, fin) {
    const enfant = {stderr:new EventEmitter(), stdin:new EventEmitter(), killed:false};
    enfant.stdin.end = () => {};
    enfant.kill = () => { enfant.killed = true; enfant.finir(new Error("Expiration fictive")); };
    const expiration = setTimeout(enfant.kill, options.timeout);
    enfant.finir = (erreur, reponse = confirmation) => {
      clearTimeout(expiration);
      enfant.exitCode = erreur ? 1 : 0;
      fin(erreur, JSON.stringify(reponse));
    };
    enfants.push(enfant);
    return enfant;
  }
  const envoyer = fileCommandes((demande, repondre) => executer(demande, repondre, lancer),journal,terminer);
  return {envoyer, enfants, commande:reduire(exemple(),skill)};
}

test("Le journal distingue les deux délais et la réponse réellement remise au relais", async t => {
  const j=collecteur();
  const {envoyer,enfants,commande}=simulerPilote(t,j.noter);
  const premier=envoyer(commande);
  await Promise.resolve();
  t.mock.timers.tick(6700);
  await premier;
  assert.deepEqual(j.codes(),["RECU","DELAI","SECOURS"]);
  const suite=envoyer({...commande,id:"long"});
  await Promise.resolve();
  enfants[1].stderr.emit("data","STUDIO_LECTURE_1\n");
  t.mock.timers.tick(4700);
  await suite;
  assert.equal((await envoyer({...commande,id:"trop-tot"})).statut,503);
  t.mock.timers.tick(14300);
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(j.codes().slice(3),["RECU","ATTENTE","OCCUPE","DELAI"]);
  assert.equal(j.lire().at(-1)[1],j.lire()[3][1]);
  assert.deepEqual(j.lire().map(ligne=>Number(ligne[3])),[0,6700,6700,0,4700,0,19000]);
});

test("Une lecture rapide garde la réponse finale même si le pilote a signalé l’envoi", async t => {
  const {envoyer, enfants, commande} = simulerPilote(t);
  const dialogue = {version:"1.0",response:{...confirmation.response,shouldEndSession:false}};
  const resultat = envoyer(commande);
  await Promise.resolve();
  enfants[0].stderr.emit("data", "STUDIO_LECTURE_1\n");
  t.mock.timers.tick(4699);
  enfants[0].finir(null, dialogue);
  assert.deepEqual(await resultat, {statut:200,reponse:dialogue});
  t.mock.timers.tick(20000);
  assert.equal(enfants[0].killed,false);
  assert.deepEqual(await envoyer(commande), {statut:200,reponse:dialogue});
});

test("À 4700 ms l’avis ferme le dialogue mais conserve la réponse et le verrou jusqu’à la fin", async t => {
  const j=collecteur();
  const {envoyer, enfants, commande} = simulerPilote(t,j.noter);
  const autre = {...commande,id:"autre"};
  const resultat = envoyer(commande);
  const doublon = envoyer(commande);
  await Promise.resolve();
  const enfant = enfants[0];
  t.mock.timers.tick(3000);
  enfant.stderr.emit("data", "STUDIO_");
  enfant.stderr.emit("data", "LECTURE_1\n");
  t.mock.timers.tick(1700);
  const avis = await resultat;
  assert.deepEqual(avis, {statut:200,reponse:{version:"1.0",response:{
    shouldEndSession:true,outputSpeech:{type:"PlainText",
      text:"Demande de lecture envoyée. Patientez, je n’ai pas encore la confirmation."}
  }}});
  assert.deepEqual(await doublon,avis);
  t.mock.timers.tick(3000);
  assert.equal(enfant.killed,false);
  assert.equal((await envoyer(autre)).statut,503);
  assert.deepEqual(await envoyer(commande),avis);
  assert.equal((await envoyer({...commande,demande:{}})).statut,400);
  assert.equal(enfants.length,1);
  enfant.finir();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(j.codes(),["RECU","DOUBLON","ATTENTE","OCCUPE","DOUBLON","CONFLIT"]);
  assert.deepEqual(await envoyer(commande),avis);
  const suite = envoyer(autre);
  await Promise.resolve();
  assert.equal(enfants.length,2);
  enfants[1].finir();
  assert.deepEqual(await suite,{statut:200,reponse:confirmation});
});

test("Un signal tardif ferme le dialogue immédiatement et le délai total reste de 19 secondes", async t => {
  const {envoyer, enfants, commande} = simulerPilote(t);
  const resultat = envoyer(commande);
  await Promise.resolve();
  t.mock.timers.tick(6000);
  const enfant = enfants[0];
  enfant.stderr.emit("data", "STUDIO_LECTURE_0\n");
  const avis = await resultat;
  assert.equal(avis.reponse.response.shouldEndSession,true);
  assert.equal(avis.reponse.response.reprompt,undefined);
  assert.match(avis.reponse.response.outputSpeech.text,/Demande de lecture envoyée/);
  assert.match(avis.reponse.response.outputSpeech.text,/Patientez/);
  t.mock.timers.tick(12999);
  assert.equal(enfant.killed,false);
  t.mock.timers.tick(1);
  assert.equal(enfant.killed,true);
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(await envoyer(commande),avis);
  const suite = envoyer({...commande,id:"suivante"});
  await Promise.resolve();
  enfants[1].finir();
  assert.equal((await suite).statut,200);
});

test("Aucun délai supplémentaire sans ligne exacte du pilote pour une intention", async t => {
  const {envoyer, enfants, commande} = simulerPilote(t);
  for (const [id, blocs] of [
    ["absent",[]], ["partiel",["STUDIO_LECTURE_1"]], ["autre",["STUDIO_LECTURE_2\n"]],
    ["prefixe",["diagnostic privé\n","STUDIO_LECTURE_1\n"]],
    ["suffixe",["STUDIO_LECTURE_1\ndiagnostic privé"]],
    ["retour",["STUDIO_LECTURE_0\r\n"]], ["ouverture",["STUDIO_LECTURE_1\n"]]
  ]) {
    const demande = id === "ouverture" ? {...commande.demande,type:"LaunchRequest"} : commande.demande;
    const resultat = envoyer({...commande,id,demande});
    await Promise.resolve();
    const enfant = enfants.at(-1);
    for (const bloc of blocs) enfant.stderr.emit("data",bloc);
    t.mock.timers.tick(6699);
    assert.equal(enfant.killed,false,id);
    t.mock.timers.tick(1);
    assert.equal(enfant.killed,true,id);
    const reponse = await resultat;
    assert.match(reponse.reponse.response.outputSpeech.text,/Pas de confirmation/,id);
    assert.doesNotMatch(JSON.stringify(reponse),/privé/);
  }
});

test("Le journal distingue une réponse prête de sa fin HTTP et d’une rupture prématurée", async () => {
  const traces=collecteur(), commande=reduire(exemple(),skill);
  let appels=0;
  const envoyer=fileCommandes(async ()=>{appels++;return confirmation;},traces.noter);
  const premier=Object.assign(new EventEmitter(),{statusCode:200});
  await envoyer(commande,premier);
  assert.deepEqual(traces.codes(),["RECU","REPONSE"]);
  premier.emit("finish");
  premier.emit("close");
  assert.deepEqual(traces.codes(),["RECU","REPONSE","HTTP"]);
  const second=new EventEmitter();
  await envoyer(commande,second);
  second.emit("close");
  second.emit("finish");
  assert.deepEqual(traces.codes().slice(-2),["DOUBLON","COUPURE"]);
  await envoyer(commande,Object.assign(new EventEmitter(),{destroyed:true}));
  assert.deepEqual(traces.codes().slice(-2),["DOUBLON","COUPURE"]);
  assert.equal(appels,1);
  assert.equal(new Set(traces.lire().map(ligne=>ligne[1])).size,1);
});

test("L’écriture des refus 400 et 503 ne se confond pas avec la réussite d’une commande",async ()=>{
  const traces=collecteur(), commande=reduire(exemple(),skill);
  let liberer;
  const envoyer=fileCommandes(()=>new Promise(resolve=>{liberer=resolve;}),traces.noter);
  const premier=envoyer(commande);
  for(const [requete,statut,code] of [
    [{...commande,id:"occupe"},503,"HTTPBUSY"],
    [{...commande,demande:{}},400,"HTTPREFUS"]
  ]){
    const res=new EventEmitter();
    res.statusCode=(await envoyer(requete,res)).statut;
    assert.equal(res.statusCode,statut);
    res.emit("finish");
    assert.equal(traces.codes().at(-1),code);
  }
  liberer(confirmation);
  await premier;
  assert.deepEqual(traces.codes(),["RECU","OCCUPE","HTTPBUSY","CONFLIT","HTTPREFUS","REPONSE"]);
});

test("Sur délai ou avis anticipé, le canal privé marque une seule fin de dialogue par tour", async t => {
  const traces=collecteur(), fins=[];
  const {envoyer,enfants}=simulerPilote(t,traces.noter,ligne=>fins.push(ligne));
  const e=exemple();
  e.session.sessionId="session-test";
  const commande=reduire(e,skill);
  const ligne="STUDIO_FIN "+commande.demande.compte+" "+commande.demande.session+"\n";
  const premier=envoyer(commande);
  await Promise.resolve();
  t.mock.timers.tick(6700);
  await premier;
  await envoyer(commande);
  assert.deepEqual(fins,[ligne]);
  const autre={...commande,id:"deuxieme"};
  const avis=envoyer(autre);
  await Promise.resolve();
  enfants[1].stderr.emit("data","STUDIO_LECTURE_1\n");
  t.mock.timers.tick(4700);
  await avis;
  await envoyer(autre);
  assert.deepEqual(fins,[ligne,ligne]);
  t.mock.timers.tick(14300);
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(fins,[ligne,ligne]);
  const rapide=envoyer({...commande,id:"troisieme"});
  await Promise.resolve();
  enfants[2].finir(null,{...confirmation,response:{shouldEndSession:false}});
  await rapide;
  assert.equal(fins.length,2);
  assert.equal(enfants.length,3);
  assert.ok(!JSON.stringify(traces.lire()).includes(commande.demande.session));
  assert.ok(!JSON.stringify(traces.lire()).includes(commande.demande.compte));
});

test("Une erreur sans session valide ne peut pas clore une autre interaction",async ()=>{
  const traces=collecteur(), fins=[], e=exemple();
  const envoyer=fileCommandes(async()=>{throw new Error("fictif");},traces.noter,l=>fins.push(l));
  const commande=reduire(e,skill);
  await envoyer(commande);
  await envoyer({...commande,id:"refus",demande:{...commande.demande,session:"autre\n"}});
  assert.equal(fins.length,0);
  e.session.sessionId="session-fictive";
  const autre={...reduire(e,skill),id:"incident"};
  await envoyer(autre);
  await envoyer(autre);
  assert.deepEqual(fins,["STUDIO_FIN "+autre.demande.compte+" "+autre.demande.session+"\n"]);
  const indisponible=fileCommandes(async()=>{throw new Error();},traces.noter,()=>{throw new Error("pipe fermé");});
  assert.equal((await indisponible(autre)).reponse.response.shouldEndSession,true);
});

function requete(port, options = {}) {
  const {url=chemin, methode="POST", corps=JSON.stringify(exemple()), entetes={}} = options;
  return new Promise((resolve,reject) => {
    const req = http.request({
      host:"127.0.0.1", port, method:methode, path:url, agent:false,
      headers:{"Content-Type":"application/json;charset=UTF-8", ...entetes}
    }, res => {
      let texte = "";
      res.on("data", bloc => { texte += bloc; });
      res.on("end", () => resolve(options.sonde
        ? [res.statusCode, texte, res.headers["x-studio-sonde"]]
        : [res.statusCode,texte]));
    });
    req.on("error",reject);
    req.end(corps);
  });
}

test("Le serveur réel rejette les requêtes non vérifiées et ne dessert aucun autre chemin", async t => {
  const reseau = t.mock.method(https,"get",() => { throw new Error("Réseau interdit"); });
  const precedentes = new Map(Object.keys(environnement).map(k => [k,process.env[k]]));
  t.after(() => {
    for (const [k,v] of precedentes) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
  });
  Object.assign(process.env,environnement,{STUDIO_ROUTE:"court"});
  assert.throws(() => creerServeur());
  process.env.STUDIO_ROUTE = route;
  const serveur = creerServeur();
  t.after(() => serveur.close());
  serveur.listen(0,"127.0.0.1");
  await once(serveur,"listening");
  const {port,address} = serveur.address();
  assert.equal(address,"127.0.0.1");
  for (const [statut,options] of [
    [404,{url:"/"}], [404,{url:chemin+"?test"}], [405,{methode:"GET",corps:""}],
    [415,{entetes:{"Content-Type":"text/plain"}}], [415,{entetes:{"Content-Encoding":"gzip"}}],
    // Vérifier le rejet sur l'en-tête avant d'envoyer les données. Sous Windows,
    // écrire 65 537 octets pendant la fermeture peut réinitialiser la connexion.
    [413,{entetes:{"Content-Length":"65537"}, corps:""}],
    [413,{entetes:{"Transfer-Encoding":"chunked"}, corps:"x".repeat(65537)}],
    [400,{corps:"{"}], [400,{corps:Buffer.from([255])}],
    [400,{}], [400,{entetes:{SignatureCertChainUrl:"https://example.invalid/echo.api/fictif.pem",
                          "Signature-256":"fictif"}}]
  ]) {
    assert.deepEqual(await requete(port,options),[statut,""]);
  }
  assert.equal(reseau.mock.callCount(),0);
});

test("Le démarrage et les refus sans signature n’émettent que le port local", {timeout:5000}, async t => {
  const enfant = spawn(process.execPath,[require.resolve("./relais_pc.js")],{
    env:{...process.env,...environnement,STUDIO_JOURNAL:"1"},stdio:["ignore","pipe","pipe"],windowsHide:true
  });
  t.after(() => enfant.kill());
  const [sortie] = await once(enfant.stdout,"data");
  assert.match(sortie.toString(),/^READY [1-9]\d{0,4}\r?\n$/);
  const port = Number(sortie.toString().split(" ")[1]);
  const autres=[];
  enfant.stdout.on("data",bloc=>autres.push(bloc));
  assert.deepEqual(await requete(port),[400,""]);
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(autres,[]);
});

test("Une sonde fixe identifie ce relais uniquement sur le chemin associé et reste refusée", async t => {
  const marqueur = "d".repeat(48);
  const config = {...environnement,STUDIO_SONDE:marqueur};
  const avant = new Map(Object.keys(config).map(k => [k,process.env[k]]));
  t.after(() => {
    for (const [k,v] of avant) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
  });
  Object.assign(process.env,config,{STUDIO_SONDE:"court"});
  assert.throws(() => creerServeur());
  process.env.STUDIO_SONDE = marqueur;
  const serveur = creerServeur();
  t.after(() => serveur.close());
  serveur.listen(0,"127.0.0.1");
  await once(serveur,"listening");
  const {port} = serveur.address();
  const probe = {sonde:true,corps:"{}"};
  assert.deepEqual(await requete(port,probe), [400,"",marqueur]);
  assert.deepEqual(await requete(port,{...probe,url:"/"}), [404,"",undefined]);
  assert.deepEqual(await requete(port,{...probe,corps:"{"}), [400,"",undefined]);
  assert.deepEqual(await requete(port,{sonde:true}), [400,"",undefined]);
});
