# Avaliku teenuse nädalakontroll

Töövoog: `.github/workflows/maintenance-health.yml`.

- Automaatne käivitus esmaspäeval kell 09.17 (`Europe/Tallinn`, ka suveajal).
- Käsitsi: GitHub → Actions → Tallinn transit weekly health → Run workflow → main.
- Ainult `jaakla/tallinn-transit` repositooriumi `main` haru; pole avaldamisõigusi.
- Rakendust ei ehitata ega avaldata. Kontrollitakse päriselt avalikku GitHub Pagesi
  rakendust ja selle praeguseid GPS-i ning In-ADS-i otspunkte.

## Kontrollid ja tõendid

Testid kasutavad tänast Tallinna kuupäeva. Sõiduplaani puhul peab iga järgneva
14 päeva kohta leiduma bussi-, trammi- ja rongireise. Test ei nõua kindlat liininumbrit,
väljumisaega ega muutumatut sõidukite arvu. Päevasel ajal täiesti tühi Tallinna
GPS-voog on viga; tühi Elroni voog võib tähendada, et kaardi piires pole ronge.
Tallinna puhul kontrollitakse voo Last-Modified aega, sest üksikmõõtmise aega allikas ei anna.

Brauseritest kontrollib mõlemas vaates päris kaarti ja GPS-markerite joonistamist,
aadressiotsingut, uksest ukseni teekonda tänavavõrgu jalgsilõikudega, saabumisaja
järgi planeerimist, peatuste otsingut ja rongiga marsruuti. JavaScripti vead,
konsooli veateated ja HTTP tõrked ebaõnnestuvad. Ekraanipilt jäädvustatakse ka
eduka kontrolli korral; vea korral säilib lisaks Playwrighti trace.

Kümne sekundi piir rakendub DOMContentLoaded ajale ja planeerija kasutusvalmidusele,
millest lahutatakse nelja suure algandmefaili võrgulaadimise ajavahemike ühend.
See ei lahuta JavaScripti/JSON-i töötlemist ega varja suurt tegelikku ooteaega:
raportis on eraldi kogu kasutusvalmiduse aeg ja algandmete laadimise aeg.
Mõõtmised on Chromiumi kontrollkeskkonnas, mitte kasutajate p95 statistika ega
mobiilside simulatsioon. Aeglane tulemus tekitab vea, mitte automaatse lävendi tõstmise.

Actionsi töö lehe **Summary** näitab kokkuvõtet; **Artifacts** sisaldab:

- `health.json`: masinloetav koondtulemus, aeg ja kontrollkoodi commit;
- `playwright.json`: täielik raport koos mõõtmiste ja andmeversioonidega;
- ekraanipildid ning vea korral trace-failid.

Avaliku andmepaketi versioonid, päritolu ajatemplid ja suurused salvestatakse
eraldi tõendina. Kontrollkoodi commit pole avaliku rakenduse versiooni tõend.
Artefakte säilitatakse 30 päeva. Püsiv staatuse töölaud ja pikem ajalugu on eraldi töö.

## Better Stack

Loo **Heartbeats → Create heartbeat**, nimi `Tallinn liigub – nädalakontroll`,
intervall 7 päeva, grace 1 päev; vali e-posti teavitused ja õige saaja.
Lisa selle salajane URL repositooriumi **Settings → Secrets and variables → Actions**
alla nimega `BETTERSTACK_WEEKLY_HEARTBEAT_URL`. Käivita töö käsitsi ja kontrolli tulemust.

Secret puudumisel testid töötavad, kuid Summary ja logi hoiatavad, et väline
teavitus pole seadistatud. Edukas täielik töö saadab heartbeat'i, vigane töö
saadab `/fail` päringu koos Actionsi raporti lingiga. Katkestatud töö ei kinnita edu.
Saladus antakse ainult eraldi teavitustööle, mis ei laadi repositooriumi ega
käivita npm-sõltuvusi või brauserit. Ära lisa URL-i avalikku koodi või raportitesse.

GitHubi ajastus võib hilineda ning avalikus passiivses repositooriumis välja
lülituda; puuduv heartbeat on selle sõltumatu valve pärast esimest edukat ühendust.
Töövoo lisamine kohalikku koopiasse ei aktiveeri ajastust: fail peab jõudma `main` harusse.

## Kohalik kontroll

```sh
cd tallinn-transit
npm ci --ignore-scripts
npx playwright install chromium
npm run test:maintenance
node scripts/maintenance-summary.mjs
```

Browser plugin not available: valideerimiseks kasutatakse olemasolevat Playwrighti.
Kohalik test ei saada Better Stacki teadet. Nädalakontroll ei uuenda lähteandmeid
ega teeke. GTFS-i uuendab allpool kirjeldatud eraldi igakuine töövoog.

## Igakuine GTFS-i uuendamine

Töövoog `.github/workflows/maintenance-gtfs.yml` käivitub iga kuu 1. kuupäeval
kell 07.43 (`Europe/Tallinn`), samuti käsitsi **Actions → Tallinn transit monthly
GTFS update → Run workflow → main**. See töötab ainult `jaakla/tallinn-transit`
repositooriumi `main` harus.

`scripts/update-gtfs.py` hangib Tallinna ja Elroni ametlikud GTFS-id. Mõlema ZIP-i
kontroll peab õnnestuma enne kohalike failide muutmist. Uuendatakse arhiivid,
tegelikud hankimisajad, suurused, SHA-256 räsid ja `acquisition.json` päritolukirjed.
Ka muutumatu arhiivi uus tegelik allalaadimine kajastub hankimisajas.
Versioonitunnus on arhiivi sisu räsi.

Seejärel koostatakse `pipeline.py` abil kanooniline pakett, kontrollitakse mõlema
arhiivi räsivastavust ning bussi-, trammi- ja rongireiside katvust tänasest
järgmise 14 päevani. Käivitatakse Pythoni, Node'i ja brauseritestid. Päris
sõiduplaani testid valivad kuupäeva hangitud paketist; sünteetilised parseri- ja
algoritmitestid säilitavad oma fikseeritud testkuupäevad.

Ainult kõigi kontrollide õnnestumisel salvestab bot lähtefailid, päritolu ja
genereeritud tulemused `main` harusse ning käivitab olemasoleva `pages.yml`
töövoo, mis kontrollib ja avaldab kogu saidi. `GITHUB_TOKEN`-iga tehtud push
ei käivita push-töövoogu, seetõttu kasutatakse selgesõnalist `workflow_dispatch`
käivitust ([GitHubi juhend](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow)).
Uuendustöö vajab `contents: write` ja `actions: write`; uusi saladusi pole vaja.
`main` haru reeglid peavad lubama selle boti push'i. Vahepealne muudatus `main`
harus peatab push'i; testimata ühendamist ega sundkirjutamist ei tehta.
Ebaõnnestunud töö saab pärast vea lahendamist käsitsi uuesti käivitada.

Töö peab ajastuse aktiveerimiseks jõudma `main` harusse. Esimese uuenduse saab
käivitada käsitsi kohe pärast ühendamist. Kontrollide artefakt säilib 90 päeva;
avalikku versiooni ja teavitusi kontrollib jätkuvalt päevane andmeaudit.
OSM-i, taustakaarti, GPS-i testkoopiaid ega Workeri seadistust see töö ei uuenda.
OSM-i jalgsivõrgul on [eraldi töövoog](#igakuine-jalgsivõrgu-uuendamine).

Kohalik kontroll (muudab kohalikke GTFS-faile, ei avalda):

```sh
cd tallinn-transit
.venv/bin/python scripts/update-gtfs.py
.venv/bin/python pipeline.py
.venv/bin/python scripts/check-data-freshness.py --check-built
npm test
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'
npm run test:browser
```

## Igakuine jalgsivõrgu uuendamine

Töövoog `.github/workflows/maintenance-walk.yml` käivitub iga kuu 15. kuupäeval
kell 14.43 (`Europe/Tallinn`), samuti käsitsi **Actions → Tallinn transit monthly
walking network update → Run workflow → main**.

`scripts/update-walk.py` hangib BBBike'i Tallinna OSM-i väljavõtte. Kui see on sama
mis praegu kasutatav, lõpeb töö edukalt ja midagi ei salvestata. Uus fail peab vastama
BBBike'i avaldatud kontrollsummale (`CHECKSUM.txt`), olema loetav ning sisaldama vähemalt
98 % praeguse väljavõtte punktidest, joontest, teedest (`highway`) ja relatsioonidest;
muidu annab töö vea ega muuda ühtki faili. Kontrollsumma mittevastavuse korral
proovitakse kokku kolm korda. Pärast kontrolli uuendatakse PBF, `project.yaml` ja
`walk-acquisition.json`, koostatakse pakett ning käivitatakse samad
kontrollid ja testid nagu GTFS-i uuendamisel.

Koostamine ja testid töötavad ainult lugemisõigusega. Eraldi avaldamistöö saab
kirjutamisõiguse, kuid ei käivita projekti koodi ega pakette: see kontrollib, et `main`
pole muutunud ja failid on täpselt need, mida testiti, ning alles siis salvestab need.
Salvestatakse ainult `project.yaml`-is kirjeldatud väljundid, nende avalikud koopiad,
päritolufailid ja üks uus jooksukirje. Muu muutunud fail peatab töö.

Enne salvestamist võrdleb `scripts/compare-walk-transfers.py` uusi ümberistumisi
`main` haru omadega. Peatused seotakse ID järgi; arvestatakse ainult peatusi, mis on
mõlemas versioonis. Töö peatub, kui mõni ümberistumine

- kadus (ka siis, kui jalgsitee pikenes üle 600 m piiri) või
- pikenes üle 100 m **ja** üle 50 %.

Aruanne on töö lehel **Summary** all ja 90 päeva artefaktis `tallinn-transit-walk-transfers`.

### Kui töö ebaõnnestub

Avalik rakendus töötab edasi senise jalgsivõrguga. Kui uuendus jääb tegemata, annab
päevane andmeaudit vea hiljemalt siis, kui tähtaeg (40 päeva) on möödas.

- **Ümberistumised muutusid.** Vaata aruandes loetletud kohad OSM-is üle.
  - Kui muudatus on OSM-i viga, paranda see OSM-is, oota BBBike'i järgmist väljavõtet
    (umbes kord nädalas) ja käivita töö uuesti ilma koodita.
  - Kui kõik loetletud muudatused on õiged, vali **Run workflow** ja kopeeri aruande
    kinnituskood väljale `accept_changes`. Nupp **Re-run jobs** koodi küsida ei saa.
  - Kood on loetletud muudatuste räsi (peatuste ID-d ning vana ja uus pikkus). Kui
    vahepeal ilmunud väljavõte või sõiduplaan muudab loendit, siis kood ei kehti ja
    uus loend tuleb üle vaadata. Üldist „luba kõik” valikut ei ole.
- **Kontrollsumma ei vasta.** BBBike võib uuendada `CHECKSUM.txt` faili PBF-ist tunde hiljem.
  Käivita töö järgmisel päeval uuesti.
- **Väljavõte on üle 2 % väiksem.** See on tõenäoliselt poolik. Oota järgmist.
- **Muutus ootamatu fail.** Vaata logist, mis selle tekitas. Kui see on uus väljund, lisa
  enne töö kordamist eraldi muudatusega `main` harusse fail ise, selle kirjeldus
  `project.yaml`-is ja kirje töövoo loendis `ALLOWED_FILES`. Uuendustöö ise uusi faile
  peale jooksukirje ei lisa.
- **Allalaadimine, koostamine või test ebaõnnestus.** Kõrvalda põhjus ja käivita töö uuesti.
- **Push lükati tagasi**, sest `main` muutus töö ajal. Käivita töö uuesti; testitud
  andmeid ei ühendata ega kirjutata sundkorras üle.
- **Andmed salvestati, kuid Pagesi käivitamine ebaõnnestus.** Käivita `pages.yml` käsitsi:
  uuendustöö kordamine ei aita, sest väljavõte on siis juba kasutusel.

GTFS-i ja jalgsivõrgu tööd kasutavad ühist `concurrency` rühma. Korraga töötab üks,
teine ootab ja alustab seejärel uuest `main` harust, seega ei tee nad kunagi push'i
samal ajal. `queue: max` lubab oodata kuni 100 käivitusel, ülejäänud GitHub tühistab;
vaikimisi tühistaks juba teine ootaja esimese. Ebaõnnestunud töö vabastab rühma ega takista teist tööd.

Iga uuendus lisab Giti ajalukku umbes 24 MB PBF-i ja muutunud jalgsivõrgu JSON-i.

Kohalik kontroll (muudab kohalikke faile, ei avalda):

```sh
cd tallinn-transit
.venv/bin/python scripts/update-walk.py
.venv/bin/python pipeline.py
.venv/bin/python scripts/compare-walk-transfers.py
```

## Igapäevane andmete värskuse kontroll

Töövoog `.github/workflows/maintenance-data.yml` käivitub iga päev kell 09.31
(`Europe/Tallinn`), samuti käsitsi **Actions → Tallinn transit daily data freshness**.
See kasutab olemasolevat secret'it `BETTERSTACK_DATA_HEARTBEAT_URL`.
Better Stacki intervall: 1 päev; grace: 6 tundi.

Iga päev kontrollitakse avaldatud sõiduplaani katvust tänasest järgmise 14 päevani
ning kooskõla avaliku päritolukirjeldusega. Tallinna ja Elroni GTFS-i ning OSM-i
jalgsivõrgu lähteversioone kontrollitakse kord kalendrikuus. Esimesel käivitamisel
kontrollitakse kõiki allikaid kohe. Järgnevad
kontrollid kasutavad võimalusel ETag/Last-Modified tingimuslikke päringuid.
GTFS-i ZIP-i pelk ümberpakkimine ei loe uuenduseks, kui tabelite sisu on sama ja
kohaliku võrdlusfaili räsi vastab päriselt avaldatud versioonile.

Kontrollimise aega ei võrdsustata allalaadimise või avaldamise ajaga. Muutumatu
kehtiv allikas võib olla vana: kinnitatud sisuvastavus hoiab seire rohelisena.
Uue versiooni leidmisel on seis `update_available`. Kui avaldatud versioon pole
enam allikaga sama ning viimasest hankimisest või sellele järgnenud kinnitatud
sisuvastavusest möödub GTFS-i puhul üle 45 või OSM-i puhul üle 40 päeva, on seis
`overdue` ning töö ebaõnnestub. Uue versiooni korduv leidmine tähtaega ei pikenda.
Võrgutõrge ei kirjuta varasemat edukat kontrolliaega üle.

Kontroll on kirjutuskaitstud: `update_available` ei tähenda, et uuendus on
staging'us testitud või production'is avaldatud. Aadressid tulevad endiselt
otse In-ADS-ist; aadressiotsingu toimimist kontrollib olemasolev nädalakontroll.
Taustakaardi uute planet-versioonide avastamine pole selle töö osa.

**Summary** näitab allikate seisud ja tähtajad. **Artifacts → tallinn-transit-data-state**
sisaldab `report.json`, `state.json` ja `summary.md`; seal on ajatemplid, räsid ja
suurused. Artefakte säilitatakse 90 päeva ning järgmine töö taastab viimase
selle sama töövoo lõpetatud `main`-käivituse oleku ka siis, kui andmeaudit leidis vea.
Ajaloo puudumisel tehakse uus tegelik allikakontroll; seda ei käsitleta varasema
eduka kontrolli tõendina. GitHubi API tõrget ei peideta puuduva ajaloo taha.

Edukas audit saadab heartbeat'i. Hilinenud uuendus, puuduv sõiduplaanikatvus või
ebaõnnestunud kontroll saadab `/fail` koos raporti lingiga. Teavitussaladus on
ainult eraldi teavitustööl. Tavakontroll ei vaja npm-i, brauserit ega LLM-i.

Kohalik käivitamine (ei saada teavitusi):

```sh
cd tallinn-transit
python3 -m unittest discover -s tests -p 'test_data_freshness.py'
python3 scripts/check-data-freshness.py
```

## Reaalajaseire ja vaiksed teavitused

Workeri ja kasutajamõju seire on eraldi. GPS-i andmetervist ei võrdsustata
staatilise sõiduplaani igapäevase auditiga ega nädalase brauserikontrolliga.

| Otspunkt | HTTP 200 | HTTP 503 | Algallikapäring |
| --- | --- | --- | --- |
| `/health/live` | Worker vastab | Workeri käivitamine/teenindamine ebaõnnestub | Ei |
| `/health/data` | Mõlemad allikad `fresh` | Vähemalt üks `stale` või `unavailable` | Ei |

Mõlemad toetavad GET/HEAD ja annavad `Cache-Control: no-store`. Data-health
loeb kahe olemasoleva Durable Objecti viimase seisu. JSON-i `sources.tallinn`
ja `sources.elron` sisaldavad `status`, `timestamp`, `ageSeconds`, `upstreamError`,
`validatedAt`, `vehicleCount` ning `lastAttempt` välju. Andmete puudumisel on
ajatempel ja vanus `null`. Külm cache annab `unavailable`; seire ei mõtle
varasemat edukat seisu välja. Andmed värskenevad kasutaja GPS-päringutega.
Kui liiklust pole üle 60 s, võib data-health näidata vananenud viimast seisu,
kuigi Worker on töökorras. See otspunkt ei soojenda cache'i ega diagnoosi
algallikat uue päringuga. See on teadlikult viimase teadaoleva seisu kontroll.

Andmete piirid on `fresh` kuni 60 s, `stale` üle 60 kuni 180 s ning
`unavailable` üle 180 s. Algallika vea korral saab kuni 180 s vanu viimaseid
edukaid andmeid olemasolevast cache'ist olekuga `stale`. Ükski tõrge ei pikenda
andmete algset aega. Brauser arvutab vanust edasi ka HTTP-cache'is ja pausil,
näitab kummagi allika hoiatust eraldi ning eemaldab aegunud markerid.
Ühe allika tõrge ei peida teise allika värskeid sõidukeid.

Workeri struktureeritud logi `gps_upstream` sisaldab `feed`, `at`, `outcome`,
`reason`, `errorClass`, `upstreamStatus` ja `durationMs` välju. Klassid on
`timeout`, `upstream_5xx`, `upstream_4xx`, `network_error`, `invalid_response`
ja `internal_error`. Korrektne tühi CSV või Elroni tühi andmeloend logitakse
`outcome: empty`, `reason: empty_response`, `errorClass: null`; see pole
upstream'i rike. Tühjus jääb nähtavaks ka `vehicleCount: 0` kaudu. Päevase
Tallinna voo ootamatut tühjust kontrollib lisaks olemasolev nädalakontroll.
Kui Elroni katvuses olevad asukohad on kõik vananenud, logitakse `expired_fixes`;
seda ei käsitleta värske tühja vaatlusena. Elroni andmete aeg pärineb mõõtmistest.
Workeri sidumise või Cache API sisemine viga annab `worker_internal_error`
logi. `wrangler.jsonc` lubab rakenduse logid, kuid mitte automaatsed invocation-logid;
otsingutekste, kasutaja asukohti ega upstream'i vastuse sisu ei logita.

### Kolme Better Stacki monitori loomine või uuendamine

Seadistus: `monitoring/betterstack.json`. Kõik on HTTP staatuse monitorid:

| Monitor | Otspunkt | Meetod | Intervall | Timeout |
| --- | --- | --- | --- | --- |
| Tallinn liigub – Worker | `/health/live` | GET (vaikimisi) | 180 s | 10 s |
| Tallinn liigub – GPS Tallinn | `/vehicles` | GET | 300 s | 15 s |
| Tallinn liigub – GPS Elron | `/trains` | GET | 300 s | 15 s |

GPS-päringud käivitavad vajadusel andmete laadimise. Passiivset `/health/data`
otspunkti enam eraldi staatusemonitorina ei kasutata: nõudluspõhine cache võib
ilma kasutajateta vananeda, kuigi uus päring toimiks. `/health/data` jääb
diagnostikaks alles ja Workeri `/health/live` seadistus ei muutu.
Kehtiv tühi andmevoog on edukas vastus. Kuni 180 s vanune fallback võib veel
anda HTTP 200; aegunud või puuduvad andmed annavad 503. Seega ei tõenda HTTP 200
alati `fresh` olekut ega sõidukite olemasolu. Workeri andmevigade käsitlust ei muudeta.
Viie minuti kontrollid teevad tavagraafikus kummalegi otspunktile 288 päringut
ööpäevas; veakinnitused võivad päringuid lisada. Need võivad uuendada ka algallika
andmeid ajal, mil rakendusel pole kasutajaid.

Kõigile kolmele:

- kontroll Euroopa piirkonnast;
- `confirmation_period: 300` ja `recovery_period: 180`;
- e-post sisse, kõned, SMS, push ja critical alert välja;
- `policy_id: null`, `team_wait: null`, monitor jääb aktiivseks.

Viie minuti confirmation algab esimesest täheldatud veast; 180/300 s kontrollisammu
tõttu pole tegelik tuvastusaeg täpselt viis minutit. Soovi korral vali kontol
toetatud sagedasem kontroll. Recovery nõuab taastunud seisu kinnitamist.
E-posti teavitused töötavad ka öösel, kuid äratavaid kanaleid ei kasutata
ühelgi monitoril ühelgi kellaajal. Varasemale eskalatsioonipoliitikale jäämine
võiks kanalisätted tühistada, seetõttu eemaldab seadistus nende kolme monitori
`policy_id` väärtuse. Teisi monitore, poliitikaid ja heartbeat'e ei muudeta.
Öist maintenance-akent ei seata: kontrollid ja intsidentide ajalugu säilivad.

```sh
cd tallinn-transit
python3 scripts/betterstack-monitoring.py plan
# Anna BETTERSTACK_API_TOKEN turvaliselt keskkonna kaudu; ära kirjuta võtit faili.
# Globaalse tokeni puhul määra ka BETTERSTACK_TEAM_NAME.
python3 scripts/betterstack-monitoring.py apply
```

`plan` näitab ainult soovitud seadistust: see ei vaja tokenit ega tee võrgupäringuid.
`apply` loeb kõik monitoride lehed ja kontrollib enne esimest kirjutust kõiki
vasteid valitud tiimis. Vasteks on soovitud URL või täpne seadistatud nimi;
Tallinna GPS-monitori puhul ka vana `/health/data` URL. Vana monitor muudetakse
PATCH-iga `/vehicles` monitoriks, säilitades ID ja intsidentide ajaloo. Kui URL on
juba käsitsi muudetud, uuendatakse sama monitori. Puuduvad monitorid luuakse POST-iga.

Mitme vaste korral (ka vana ja uue URL-i samaaegsel olemasolul), korduva
seadistuse või mitmele seadistusele vastava sama ID korral peatub käsk enne
kirjutamist. Vaata konflikt Better Stackis üle; skript ei kustuta ega peata
üleliigseid monitore automaatselt. Seadistus ja olemasolevad nimed/URL-id peavad
olema tuvastatavad: kui nii nimi kui ka URL on tundmatuseni muudetud, ei saa
skript nende varasemat identiteeti taastada. Käivita ainult üks `apply` korraga;
eelkontroll ei ole API tehing ja API vea järel võib osa uuendusi olla tehtud.
Korduskäivitus kasutab juba loodud või uuendatud monitore.

Pärast eraldi lubatud rakendamist kontrolli Better Stackis kõigi kolme monitori
kanaleid ja perioode. See seadistuse muudatus ei vaja Workeri ega kasutajaliidese
avaldamist. PR, kohalik test ja `plan` ei muuda aktiivseid monitore; selleks on
vaja eraldi `apply` käivitust. Testid kasutavad ainult API testkoopiat:

```sh
python3 -m unittest discover -s tests -p 'test_betterstack_monitoring.py'
```

Seadistuse alus: Better Stacki [monitoride loomise API](https://betterstack.com/docs/uptime/api/create-a-new-monitor/),
[uuendamise API](https://betterstack.com/docs/uptime/api/update-an-existing-monitor/)
ja [monitoride väljad](https://betterstack.com/docs/uptime/api/list-all-existing-monitors/).

### Hommikune koondraport

`.github/workflows/maintenance-incidents.yml` koostab iga päev kell 09.20
(`Europe/Tallinn`) kõigi kolme monitori hetkeoleku ja viimase 24 tunni intsidentide
raporti. Ka varem alanud lahtised ja selle perioodi jooksul taastunud intsidendid
kaasatakse. Raport loeb Better Stacki ajalugu; see ei ava, sulge ega kustuta
intsidente. Koondfail jääb 90 päevaks Actionsi artefaktiks ning saadetakse
e-postiga SMTP STARTTLS-i kaudu. Töö vajab ainult Pythoni standardteeki.
Raport nõuab iga seadistatud URL-i kohta täpselt ühte monitori valitud tiimis;
puuduv või korduv monitor annab vea. Seetõttu tuleb pärast selle konfiguratsiooni
ühendamist monitorid eraldi rakendada, enne kui uus koondraport saab õnnestuda.

Lisa repositooriumi Actionsi secrets:

- `BETTERSTACK_API_TOKEN` – vastava tiimi lugemisõigusega token raportiks;
- `MONITORING_EMAIL_FROM` ja `MONITORING_EMAIL_TO` – saatja ja saaja;
- `MONITORING_SMTP_HOST`, `MONITORING_SMTP_USERNAME`, `MONITORING_SMTP_PASSWORD`.

Valikulised Actionsi variables on `BETTERSTACK_TEAM_NAME` (globaalse tokeniga)
ja `MONITORING_SMTP_PORT` (vaikimisi 587). API token antakse ainult lugemise
sammule, SMTP saladused ainult saatmise sammule. Seadistuse `apply` käsk vajab
eraldi kirjutamisõigusega tokenit; päevatöö ei käivita seda käsku.

Käivita töö esmalt käsitsi ja kontrolli raporti saabumist. Seejärel määra
Actionsi variable `MONITORING_DIGEST_ENABLED=true`, et ajastus aktiveerida.
Secret'ite puudumine annab käsitsi kontrollis vea; edu ei väideta ega e-posti
saatmist ei jäeta vaikselt vahele. Fail peab ajastuse toimimiseks olema `main` harus.
Kohalik raporti eelvaade ei saada kirja:

```sh
python3 scripts/betterstack-monitoring.py report --output /tmp/tallinn-incidents.txt
```

Raporti allikas on Better Stacki [intsidentide API](https://betterstack.com/docs/uptime/api/list-all-incidents/).
Selle muudatusega tarnitakse seadistus ja juhend; Better Stacki kontol monitoride
aktiveerimine ning SMTP/GitHubi secret'ite lisamine on eraldi käivitustoimingud.
